"""Transactional outbox consumed by n8n. PostgreSQL owns all money/decision invariants."""
from datetime import timedelta
import hmac
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import or_, select

from app.config import ai_enabled
from app.desk_models import Analysis, AutomationJob, DeskSettings, Team
from app.desk_schemas import AIRecommendation, AnalysisRequest, SettingsInput
from app.models import TicketRecord
from app.services.desk_analysis import auto_triage, run_analysis
from app.services.desk_support import audit, digest, now, settings_record, sources_current, touch, work_record

FINAL = {"done", "escalated", "cancelled"}
LEASE_SECONDS = 120


def enqueue(session, ticket):
    configuration = session.get(DeskSettings, 1)
    if not configuration or not SettingsInput.model_validate(configuration.values).automation_enabled or ticket.status == "resolved":
        return
    settings = SettingsInput.model_validate(configuration.values)
    job_id = str(uuid4())
    job = AutomationJob(id=job_id, ticket_id=ticket.id, ticket_revision=ticket.revision,
                        analysis_id=str(uuid5(NAMESPACE_URL, "resolveai:automation:" + job_id)), mock=settings.automation_mock,
                        status="pending", attempts=0)
    session.add(job)
    audit(session, "automation.enqueued", ticket.id, actor="automation-policy", job_id=job_id, mock=job.mock)


def job_view(job):
    return {key: getattr(job, key) for key in ("id", "ticket_id", "ticket_revision", "analysis_id", "mock", "status", "attempts", "error", "created_at", "updated_at")}


def claim(session):
    # Maintenance runs even when AI automation is switched off. Neither path invokes the SDK.
    from app.services.sla import sweep
    from app.portal import recover
    sweep(session)
    recover(session)
    configuration = settings_record(session, lock=True)
    if not SettingsInput.model_validate(configuration.values).automation_enabled:
        session.commit(); return []
    job = session.scalar(select(AutomationJob).where(AutomationJob.status.not_in(FINAL),
        or_(AutomationJob.lease_until.is_(None), AutomationJob.lease_until < now()))
        .order_by(AutomationJob.created_at, AutomationJob.id).with_for_update(skip_locked=True).limit(1))
    if job is None:
        session.commit(); return []
    job.lease_token = str(uuid4())
    job.lease_until = now() + timedelta(seconds=LEASE_SECONDS)
    job.attempts += 1
    if job.status == "analyzing":
        prior = session.get(Analysis, job.analysis_id)
        job.status = "analyzed"
        if prior is None or prior.status == "running":
            job.error = "Przerwane lub nadal trwające wywołanie. Wymagana weryfikacja konsultanta, bez ponawiania API."
    if job.status == "pending": job.status = "leased"
    job.updated_at = now()
    audit(session, "automation.claimed", job.ticket_id, actor="n8n", job_id=job.id, attempt=job.attempts)
    session.commit()
    return [dict(id=job.id, lease_token=job.lease_token)]


def locked_job(session, job_id, lease_token):
    configuration = settings_record(session, lock=True)
    job = session.get(AutomationJob, str(job_id))
    if job is None: raise HTTPException(404, "Automation job not found")
    ticket = session.scalar(select(TicketRecord).where(TicketRecord.id == job.ticket_id).with_for_update().execution_options(populate_existing=True)) if job.ticket_id is not None else None
    job = session.scalar(select(AutomationJob).where(AutomationJob.id == str(job_id)).with_for_update().execution_options(populate_existing=True))
    if not job.lease_token or not hmac.compare_digest(job.lease_token, str(lease_token)):
        raise HTTPException(409, "Lease changed; claim the job again")
    if job.status not in FINAL and (not job.lease_until or job.lease_until < now()):
        raise HTTPException(409, "Lease expired; claim the job again")
    return SettingsInput.model_validate(configuration.values), configuration, job, ticket


def cancel(session, job, reason):
    job.status, job.error, job.updated_at = "cancelled", reason, now()
    audit(session, "automation.cancelled", job.ticket_id, actor="n8n", job_id=job.id, reason=reason)


def disposition(session, settings, configuration, job, ticket):
    if job.status in FINAL: return "finished", job.error or "Zadanie zakończone."
    row = session.get(Analysis, job.analysis_id, populate_existing=True)
    if job.error or row is None or row.status != "completed" or row.review != "pending":
        return "escalate", job.error or "Wynik nie jest dostępny lub wymaga ręcznej weryfikacji. Nie ponawiamy API."
    if ticket is None or ticket.revision != row.ticket_revision or digest(ticket) != row.ticket_hash:
        return "cancel", "Zgłoszenie zostało zmienione lub usunięte."
    recommendation = AIRecommendation.model_validate(row.result)
    team_ids = [recommendation.primary_team_id] + recommendation.supporting_team_ids
    teams_valid = recommendation.primary_team_id is not None and all(
        (team := session.get(Team, team_id, populate_existing=True)) is not None and team.active for team_id in team_ids)
    evidence = bool(recommendation.citations) and sources_current(session, row.sources)
    safe = (settings.auto_route and teams_valid and evidence and row.config_revision == configuration.revision
            and not recommendation.requires_human and recommendation.confidence >= settings.confidence_threshold
            and not set(recommendation.categories) & {"security", "access"})
    if safe: return "route", "Triage spełnia bieżące reguły automatyzacji."
    return "escalate", "Wymagana decyzja konsultanta: reguły, pewność, kategorie ryzyka, zespół lub źródła."


def response(session, settings, configuration, job, ticket):
    decision, reason = disposition(session, settings, configuration, job, ticket)
    return dict(id=job.id, lease_token=job.lease_token, status=job.status, disposition=decision, reason=reason)


def analyze(session, job_id, lease_token):
    settings, configuration, job, ticket = locked_job(session, job_id, lease_token)
    if job.status in FINAL: return response(session, settings, configuration, job, ticket)
    if ticket is None or ticket.revision != job.ticket_revision or not settings.automation_enabled:
        cancel(session, job, "Zgłoszenie zmienione/usunięte lub automatyzacja wyłączona.")
        session.commit(); return response(session, settings, configuration, job, ticket)
    existing = session.get(Analysis, job.analysis_id)
    if existing is not None:
        # A previous network request may have completed without n8n receiving its response.
        if existing.status == "running": job.error = "Poprzednie wywołanie ma niepewny wynik. Nie wykonano kolejnego wywołania API."
        job.status = "analyzed"; job.updated_at = now()
        session.commit(); return response(session, settings, configuration, job, ticket)
    if job.status == "analyzing":
        # Do not race a worker between its durable transition and the analysis reservation.
        raise HTTPException(409, "Analysis is starting; retry this job after its lease expires")
    if job.error:
        job.status = "analyzed"
        session.commit(); return response(session, settings, configuration, job, ticket)
    demo = (session.get_bind().url.database or "").startswith("resolveai_demo")
    if job.attempts > 5 or (demo and not job.mock and not ai_enabled()) or (not job.mock and settings.automation_mock):
        job.status = "analyzed"; job.error = "Wstrzymano zadanie zgodnie z limitem prób lub trybem analizy."
        session.commit(); return response(session, settings, configuration, job, ticket)
    job.status = "analyzing"; job.updated_at = now()
    analysis_id, expected_revision, mock, ticket_id = job.analysis_id, job.ticket_revision, job.mock, job.ticket_id
    session.commit()
    error = None
    try:
        run_analysis(session, ticket_id, AnalysisRequest(request_id=UUID(analysis_id), expected_revision=expected_revision, mock=mock), defer_routing=True)
    except HTTPException as failure:
        session.rollback()
        error = f"Analiza wstrzymana (HTTP {failure.status_code}); wymagana obsługa ręczna."
    settings, configuration, job, ticket = locked_job(session, job_id, lease_token)
    if job.status not in FINAL:
        job.status = "analyzed"; job.error = error; job.updated_at = now()
    result = response(session, settings, configuration, job, ticket)
    session.commit()
    return result


def finish(session, job_id, lease_token, requested):
    settings, configuration, job, ticket = locked_job(session, job_id, lease_token)
    if job.status in FINAL: return response(session, settings, configuration, job, ticket)
    if ticket is None or ticket.revision != job.ticket_revision or not settings.automation_enabled:
        cancel(session, job, "Nie nadpisano ręcznej zmiany; zadanie anulowane lub automatyzacja wyłączona.")
    else:
        decision, reason = disposition(session, settings, configuration, job, ticket)
        if requested == "route" and decision != "route":
            raise HTTPException(409, "Routing no longer allowed; escalate or refresh job state")
        row = session.get(Analysis, job.analysis_id)
        if requested == "route":
            if not auto_triage(session, ticket, row): raise HTTPException(409, "Recommendation is no longer current")
            row.review = "auto_applied"
            job.status = "done"
            audit(session, "automation.routed", ticket.id, actor="n8n", job_id=job.id, analysis_id=row.id, mock=job.mock,
                  primary_team_id=row.result.get("primary_team_id", row.result.get("team_id")), supporting_team_ids=row.result.get("supporting_team_ids", []))
        else:
            if not job.error and auto_triage(session, ticket, row): row.review = "auto_applied"
            work = work_record(session, ticket.id)
            work.escalated = True; work.escalation_reason = ("n8n: " + reason)[:2000]
            if work.team_id is None:
                l1 = next((team for team in session.scalars(select(Team).where(Team.active.is_(True))) if "service desk" in team.name.lower() or "l1" in team.name.lower()), None)
                work.team_id = l1.id if l1 else None  # Never guess an arbitrary specialist on an uncertain result.
            touch(ticket)
            if row is not None and row.status == "completed" and row.review == "pending":
                row.ticket_revision = ticket.revision
            job.status = "escalated"
            audit(session, "automation.escalated", ticket.id, actor="n8n", job_id=job.id, analysis_id=job.analysis_id, mock=job.mock, reason=reason)
        job.error = reason if requested != "route" else None
        job.updated_at = now()
    result = response(session, settings, configuration, job, ticket)
    session.commit()
    return result
