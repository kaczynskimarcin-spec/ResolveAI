from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_session
from app.desk_models import Analysis, AuditEvent, AutomationJob, DeskSettings, KnowledgeDocument, Team, TicketWork, PortalCase, SlaClock
from app.desk_schemas import AIRecommendation, AnalysisRequest, DocumentInput, DocumentUpdate, ReviewRequest, SettingsInput, SettingsUpdate, TeamInput, WorkUpdate
from app.models import TicketRecord
from app.schemas import Ticket
from app.services.desk_analysis import analysis_view, apply_recommendation, run_analysis, ticket_for_update
from app.services.desk_support import audit, carry_recommendation, digest, index_document, now, retrieve, settings_record, sources_current, touch, work_record
from app.services.automation import FINAL, job_view
from app.services import conversation, sla

ASSETS = Path(__file__).resolve().parent / "static" / "desk"
router = APIRouter(prefix="/desk", tags=["service-desk"])
DB = Annotated[Session, Depends(get_session)]
SOON = timedelta(minutes=30)


@router.get("", include_in_schema=False)
def dashboard():
    return FileResponse(ASSETS / "index.html", headers={"Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})


def view_ticket(ticket, work=None):
    return dict(**Ticket.model_validate(ticket).model_dump(), revision=ticket.revision,
                created_at=ticket.created_at, updated_at=ticket.updated_at, resolved_at=ticket.resolved_at,
                team_id=work.team_id if work else None, category=work.category if work else "other",
                primary_team_id=work.team_id if work else None, categories=work.categories if work else ["other"],
                supporting_team_ids=work.supporting_team_ids if work else [],
                escalated=work.escalated if work else False, escalation_reason=work.escalation_reason if work else "",
                handling_minutes=work.handling_minutes if work else 0)


@router.get("/api/settings")
def get_settings(session: DB):
    row = settings_record(session)
    session.commit()
    return dict(revision=row.revision, **SettingsInput.model_validate(row.values).model_dump())


@router.put("/api/settings")
def update_settings(payload: SettingsUpdate, session: DB):
    from app.config import environment
    if environment()=='pilot' and (payload.automation_mock or payload.rag_mode=='hybrid_demo'):
        raise HTTPException(422,'Pilot obsługuje rzeczywiste AI i firmową wiedzę. Reguły lokalne działają tylko w instalacji lokalnej.')
    if environment()=='pilot' and payload.rag_mode=='semantic_openai':
        raise HTTPException(422,'W pilocie użyj wyszukiwania tekstowego. Płatny indeks semantyczny wymaga osobnego przygotowania firmowego korpusu.')
    row = settings_record(session, lock=True)
    if row.revision != payload.revision:
        raise HTTPException(409, "Ustawienia zmieniono w innym oknie. Odśwież formularz.")
    row.values = SettingsInput.model_validate(payload.model_dump(exclude={"revision"})).model_dump()
    row.revision += 1
    audit(session, "settings.updated", revision=row.revision)
    session.commit()
    return dict(revision=row.revision, **row.values)


@router.get("/api/teams")
def teams(session: DB):
    return [dict(id=row.id, name=row.name, description=row.description, active=row.active)
            for row in session.scalars(select(Team).order_by(Team.id))]


@router.post("/api/teams", status_code=201)
def add_team(payload: TeamInput, session: DB):
    configuration = settings_record(session, lock=True)
    row = Team(**payload.model_dump())
    session.add(row)
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, "Zespół o tej nazwie już istnieje.") from None
    audit(session, "team.created", team_id=row.id)
    configuration.revision += 1
    session.commit()
    return dict(id=row.id, **payload.model_dump())


@router.put("/api/teams/{team_id}")
def update_team(team_id: int, payload: TeamInput, session: DB):
    # Share the budget/configuration lock with AI reservations, keeping configuration transitions ordered.
    configuration = settings_record(session, lock=True)
    row = session.get(Team, team_id)
    if row is None:
        raise HTTPException(404, "Team not found")
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, "Zespół o tej nazwie już istnieje.") from None
    audit(session, "team.updated", team_id=row.id)
    configuration.revision += 1
    session.commit()
    return dict(id=row.id, **payload.model_dump())


@router.get("/api/knowledge")
def knowledge(session: DB, q: str = Query(default="", max_length=200), limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0)):
    query = select(KnowledgeDocument)
    if q:
        query = query.where(or_(KnowledgeDocument.title.icontains(q, autoescape=True), KnowledgeDocument.content.icontains(q, autoescape=True)))
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    return dict(total=count, items=[dict(id=row.id, title=row.title, active=row.active, employee_visible=row.employee_visible, version=row.version, updated_at=row.updated_at)
                for row in session.scalars(query.order_by(KnowledgeDocument.updated_at.desc(), KnowledgeDocument.id).limit(limit).offset(offset))])


@router.get("/api/knowledge/{document_id}")
def get_document(document_id: int, session: DB):
    row = session.get(KnowledgeDocument, document_id)
    if row is None:
        raise HTTPException(404, "Document not found")
    return dict(id=row.id, title=row.title, content=row.content, active=row.active, employee_visible=row.employee_visible, version=row.version)


@router.post("/api/knowledge", status_code=201)
def add_document(payload: DocumentInput, session: DB):
    row = KnowledgeDocument(**payload.model_dump(), version=1)
    session.add(row)
    index_document(session, row)
    audit(session, "knowledge.created", document_id=row.id, version=row.version)
    session.commit()
    return dict(id=row.id, version=row.version)


@router.put("/api/knowledge/{document_id}")
def update_document(document_id: int, payload: DocumentUpdate, session: DB):
    row = session.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == document_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Document not found")
    if row.version != payload.version:
        raise HTTPException(409, "Artykuł został zmieniony. Odśwież formularz.")
    for key, value in payload.model_dump(exclude={"version"}).items():
        setattr(row, key, value)
    row.version += 1
    row.updated_at = now()
    index_document(session, row)
    audit(session, "knowledge.updated", document_id=row.id, version=row.version, active=row.active)
    session.commit()
    return dict(id=row.id, version=row.version)


@router.delete("/api/knowledge/{document_id}", status_code=204)
def delete_document(document_id: int, session: DB):
    row = session.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == document_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Document not found")
    session.delete(row)
    audit(session, "knowledge.deleted", document_id=document_id)
    session.commit()
    return Response(status_code=204)


@router.get("/api/search")
def search_knowledge(session: DB, q: str = Query(min_length=1, max_length=500)):
    return retrieve(session, q)


@router.get("/api/tickets")
def ticket_queue(session: DB, q: str = Query(default="", max_length=100), status: Literal["open", "new", "in_progress", "resolved"] | None = None,
                 priority: Literal["low", "medium", "high"] | None = None, escalated: bool | None = None,
                 team_id: int | None = Query(default=None, gt=0, le=2**31 - 1), unassigned: bool = False, overdue: bool = False, awaiting: bool = False,
                 sort: Literal["newest", "oldest", "urgent"] = "newest",
                 limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0)):
    waiting = conversation.awaiting()
    query = select(TicketRecord, TicketWork, waiting.label("awaiting_reply")).outerjoin(TicketWork).outerjoin(SlaClock, SlaClock.ticket_id == TicketRecord.id)
    q = q.strip()
    if q:
        matches = [TicketRecord.title.icontains(q, autoescape=True), TicketRecord.description.icontains(q, autoescape=True)]
        number = q.removeprefix("#")
        if number.isascii() and number.isdigit() and len(number) <= 9:
            # "#12" means exactly that ticket; a bare number may also occur in the text.
            matches = [TicketRecord.id == int(number)] + ([] if q.startswith("#") else matches)
        query = query.where(or_(*matches))
    if status == "open":
        query = query.where(TicketRecord.status != "resolved")
    elif status:
        query = query.where(TicketRecord.status == status)
    if priority:
        query = query.where(TicketRecord.priority == priority)
    if escalated is not None:
        query = query.where(func.coalesce(TicketWork.escalated, False) == escalated)
    if team_id is not None:
        query = query.where(TicketWork.team_id == team_id)
    if unassigned:
        query = query.where(TicketWork.team_id.is_(None))
    late, due = sla.late(), sla.next_due()
    if overdue:
        query = query.where(late)
    if awaiting:
        query = query.where(waiting)
    order = {"newest": [TicketRecord.id.desc()], "oldest": [TicketRecord.id],
        "urgent": [TicketRecord.status == "resolved", func.coalesce(late, False).desc(), func.coalesce(due < now() + SOON, False).desc(), waiting.desc(), func.coalesce(TicketWork.escalated, False).desc(),
                   case({"high": 0, "medium": 1}, value=TicketRecord.priority, else_=2), due.asc().nulls_last(), TicketRecord.id]}[sort]
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.execute(query.order_by(*order).limit(limit).offset(offset)).all()
    ids = [row[0].id for row in rows]
    recent = session.scalars(select(Analysis).where(Analysis.ticket_id.in_(ids)).distinct(Analysis.ticket_id).order_by(Analysis.ticket_id, Analysis.created_at.desc())).all() if ids else []
    lookup = {row.ticket_id: dict(status=row.status, review=row.review, mock=row.mock) for row in recent}
    jobs = session.scalars(select(AutomationJob).where(AutomationJob.ticket_id.in_(ids)).distinct(AutomationJob.ticket_id).order_by(AutomationJob.ticket_id, AutomationJob.created_at.desc())).all() if ids else []
    job_lookup = {row.ticket_id: job_view(row) for row in jobs}
    clocks = {row.ticket_id: row for row in session.scalars(select(SlaClock).where(SlaClock.ticket_id.in_(ids)))} if ids else {}
    return dict(total=count, items=[dict(**view_ticket(ticket, work), awaiting_reply=awaiting_reply, analysis=lookup.get(ticket.id), automation=job_lookup.get(ticket.id), sla=sla.view(clocks.get(ticket.id),ticket)) for ticket, work, awaiting_reply in rows])


@router.get("/api/tickets/{ticket_id}")
def ticket_detail(ticket_id: int, session: DB):
    from app.auth import actor_names, audit_views
    row = session.get(TicketRecord, ticket_id)
    if row is None:
        raise HTTPException(404, "Ticket not found")
    analyses = session.scalars(select(Analysis).where(Analysis.ticket_id == ticket_id).order_by(Analysis.created_at.desc()).limit(30))
    events = session.scalars(select(AuditEvent).where(AuditEvent.ticket_id == ticket_id).order_by(AuditEvent.id.desc()).limit(50))
    jobs = session.scalars(select(AutomationJob).where(AutomationJob.ticket_id == ticket_id).order_by(AutomationJob.created_at.desc()).limit(10))
    # Only portal tickets have a recipient; null hides the conversation for the others.
    thread = conversation.messages(session, ticket_id) if session.scalar(select(PortalCase.id).where(PortalCase.ticket_id == ticket_id)) else None
    names = actor_names(session, thread or [])
    return dict(ticket=view_ticket(row, session.get(TicketWork, ticket_id)), messages=None if thread is None else
                [dict(id=item.id, author=item.author, name=names[item.actor], body=item.body, created_at=item.created_at) for item in thread], sla=sla.view(session.get(SlaClock, ticket_id), row), analyses=[analysis_view(item) for item in analyses], automation=[job_view(item) for item in jobs],
                audit=audit_views(session,events,details=True))


@router.patch("/api/tickets/{ticket_id}/work")
def manual_work(ticket_id: int, payload: WorkUpdate, session: DB):
    row = ticket_for_update(session, ticket_id, payload.expected_revision)
    for team_id in ([payload.team_id] if payload.team_id is not None else []) + payload.supporting_team_ids:
        team = session.get(Team, team_id)
        if team is None or not team.active:
            raise HTTPException(422, "Wybierz aktywny zespół.")
    if payload.escalated and not payload.escalation_reason.strip():
        raise HTTPException(422, "Podaj powód eskalacji.")
    work = work_record(session, ticket_id)
    before = (work.team_id, work.categories or [work.category], work.supporting_team_ids or [], row.priority)
    reclassified = before != (payload.team_id, payload.categories, payload.supporting_team_ids, payload.priority)
    work.team_id = payload.team_id
    work.category = payload.category
    work.categories = payload.categories
    work.supporting_team_ids = payload.supporting_team_ids
    work.escalated = payload.escalated
    work.escalation_reason = payload.escalation_reason if payload.escalated else ""
    work.handling_minutes += payload.add_handling_minutes
    row.status, row.priority = payload.status, payload.priority
    sla.retarget(session, row)
    from app.portal import operator_touch
    operator_touch(session, row)
    if payload.record_response: sla.record_response(session, row)
    touch(row)
    carry_recommendation(session, row, payload.expected_revision, reclassified=reclassified)
    audit(session, "ticket.manual_update", ticket_id, note=payload.note, team_id=work.team_id,
          category=work.category, status=row.status, priority=row.priority, escalated=work.escalated,
          categories=work.categories, primary_team_id=work.team_id, supporting_team_ids=work.supporting_team_ids,
          added_minutes=payload.add_handling_minutes)
    session.commit()
    return view_ticket(row, work)


@router.post("/api/tickets/{ticket_id}/messages", status_code=201)
def reply(ticket_id: int, payload: conversation.ReplyInput, session: DB):
    # Same lock order as the portal.
    row = session.scalar(select(TicketRecord).where(TicketRecord.id == ticket_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Ticket not found")
    case = session.scalar(select(PortalCase).where(PortalCase.ticket_id == ticket_id).with_for_update())
    if case is None:
        raise HTTPException(409, "To zgłoszenie nie pochodzi z portalu, więc nie ma odbiorcy odpowiedzi.")
    thread = conversation.messages(session, ticket_id)
    if payload.resolve and payload.seen_messages is not None and str(payload.request_id) not in {item.id for item in thread} and len(thread) != payload.seen_messages:
        raise HTTPException(409, "Pracownik napisał w międzyczasie. Przeczytaj wiadomość, zanim zakończysz sprawę.")
    if conversation.post(session, row, payload, "consultant"):
        case.consultant_involved = True
        if case.state in {"open", "recommended"}:
            case.state = "escalated"
        sla.record_response(session, row)
        status = "resolved" if payload.resolve else "in_progress" if row.status == "new" else row.status
        if status != row.status:
            # Replying takes the ticket; no separate click for its status.
            revision, row.status = row.revision, status
            if status == "resolved": case.state = "operator_resolved"
            touch(row)
            carry_recommendation(session, row, revision)
            audit(session, "ticket.resolved_with_reply" if payload.resolve else "ticket.taken", ticket_id, status=status)
    session.commit()
    return dict(id=str(payload.request_id))


@router.post("/api/tickets/{ticket_id}/analyses")
def analyze_ticket(ticket_id: int, payload: AnalysisRequest, session: DB):
    job = session.scalar(select(AutomationJob).where(AutomationJob.ticket_id == ticket_id,
        AutomationJob.ticket_revision == payload.expected_revision, AutomationJob.status.not_in(FINAL)).limit(1))
    if job:
        config = settings_record(session)
        if SettingsInput.model_validate(config.values).automation_enabled or job.status != "pending":
            raise HTTPException(409, "Analizę obsługuje kolejka n8n. Nie uruchomiono drugiego wywołania.")
        job.status = "cancelled"; job.error = "Wybrano analizę ręczną po wyłączeniu automatyzacji."
        audit(session, "automation.cancelled", ticket_id, job_id=job.id)
        session.commit()
    return analysis_view(run_analysis(session, ticket_id, payload))


@router.get("/api/analyses")
def analyses(session: DB, limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0)):
    return dict(total=session.scalar(select(func.count()).select_from(Analysis)),
                items=[analysis_view(row) for row in session.scalars(select(Analysis).order_by(Analysis.created_at.desc()).limit(limit).offset(offset))])


@router.post("/api/analyses/{analysis_id}/review")
def review_analysis(analysis_id: str, payload: ReviewRequest, session: DB):
    # Configuration -> ticket -> analysis, consistently with result publication.
    settings_record(session, lock=True)
    existing = session.get(Analysis, analysis_id)
    if existing is None or existing.ticket_id is None:
        raise HTTPException(404, "Analysis or ticket not found")
    ticket = ticket_for_update(session, existing.ticket_id, payload.expected_revision)
    row = session.scalar(select(Analysis).where(Analysis.id == analysis_id).with_for_update().execution_options(populate_existing=True))
    if row.status != "completed" or row.review != "pending":
        raise HTTPException(409, "Ta analiza nie oczekuje na decyzję.")
    if payload.decision == "accept":
        config = session.get(DeskSettings, 1, populate_existing=True)
        if ticket.revision != row.ticket_revision or digest(ticket) != row.ticket_hash or config.revision != row.config_revision or not sources_current(session, row.sources):
            raise HTTPException(409, "Analiza jest nieaktualna. Wykonaj nową analizę.")
        apply_recommendation(session, ticket, AIRecommendation.model_validate(row.result))
        sla.retarget(session, ticket)
        row.review = "accepted"
    else:
        row.review = "rejected"
    audit(session, "analysis." + row.review, ticket.id, analysis_id=row.id, note=payload.note, mock=row.mock)
    from app.portal import operator_touch
    operator_touch(session, ticket)
    session.commit()
    return analysis_view(row)


@router.get("/api/overview")
def overview(session: DB):
    from app.config import paid_enabled,environment
    configuration = settings_record(session)
    settings = SettingsInput.model_validate(configuration.values)
    session.commit()
    counts = dict(session.execute(select(TicketRecord.status, func.count()).group_by(TicketRecord.status)).all())
    live = Analysis.mock.is_(False)
    completed = Analysis.status == "completed"
    analyzed = session.scalar(select(func.count(func.distinct(Analysis.ticket_id))).where(live, completed))
    auto = session.scalar(select(func.count(func.distinct(Analysis.ticket_id))).where(live, completed, Analysis.review == "auto_applied"))
    known_cost, reserved_cost, uncertain = session.execute(select(
        func.coalesce(func.sum(Analysis.cost_usd), 0), func.coalesce(func.sum(func.coalesce(Analysis.cost_usd, Analysis.reserved_usd)), 0),
        func.count().filter(Analysis.cost_usd.is_(None))).where(live)).one()
    day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    day_spend = session.scalar(select(func.coalesce(func.sum(func.coalesce(Analysis.cost_usd, Analysis.reserved_usd)), 0)).where(live, Analysis.created_at >= day))
    tracked_count, tracked_minutes = session.execute(select(func.count(), func.coalesce(func.sum(TicketWork.handling_minutes), 0)).join(TicketRecord)
        .where(TicketRecord.status == "resolved", TicketWork.handling_minutes > 0)).one()
    avg_resolution = session.scalar(select(func.avg(func.extract("epoch", TicketRecord.resolved_at - TicketRecord.created_at) / 60))
        .where(TicketRecord.created_at.is_not(None), TicketRecord.resolved_at >= TicketRecord.created_at))
    savings_minutes = settings.baseline_minutes * tracked_count - tracked_minutes if settings.baseline_minutes > 0 and tracked_count else None
    gross = savings_minutes / 60 * settings.hourly_cost_usd if savings_minutes is not None and settings.hourly_cost_usd > 0 else None
    categories = session.execute(select(TicketWork.category, func.count()).group_by(TicketWork.category)).all()
    return dict(total_tickets=sum(counts.values()), status_counts=counts,
        environment=environment(),paid_approved=paid_enabled(),
        escalated=session.scalar(select(func.count()).select_from(TicketWork).join(TicketRecord).where(TicketWork.escalated.is_(True), TicketRecord.status != "resolved")),
        awaiting=session.scalar(select(func.count()).select_from(TicketRecord).where(conversation.awaiting())),
        overdue=session.scalar(select(func.count()).select_from(TicketRecord).join(SlaClock).where(sla.late())),
        unassigned=session.scalar(select(func.count()).select_from(TicketRecord).outerjoin(TicketWork).where(TicketWork.team_id.is_(None), TicketRecord.status != "resolved")),
        knowledge_documents=session.scalar(select(func.count()).select_from(KnowledgeDocument).where(KnowledgeDocument.active.is_(True))),
        analyzed_tickets=analyzed, auto_triaged_tickets=auto, automation_percent=round(100 * auto / analyzed, 1) if analyzed else None,
        fully_automated_resolutions=0, ai_cost_usd=known_cost, ai_budget_committed_usd=reserved_cost, uncertain_cost_requests=uncertain,
        daily_committed_usd=day_spend, daily_budget_usd=settings.daily_budget_usd,
        average_handling_minutes=tracked_minutes / tracked_count if tracked_count else None, tracked_resolved_tickets=tracked_count,
        average_resolution_minutes=float(avg_resolution) if avg_resolution is not None else None,
        estimated_saved_minutes=savings_minutes, estimated_gross_savings_usd=gross,
        estimated_net_savings_usd=gross - reserved_cost if gross is not None else None,
        category_counts=dict(categories), live_enabled=settings.live_enabled, auto_route=settings.auto_route,
        automation_enabled=settings.automation_enabled, automation_mock=settings.automation_mock,
        automation_pending=session.scalar(select(func.count()).select_from(AutomationJob).where(AutomationJob.status.not_in(FINAL))),
        notes="Automatyzacja = zgłoszenia z automatycznym triage / zgłoszenia analizowane w OpenAI. Reguły lokalne są liczone osobno. Oszczędności są scenariuszem na podstawie ręcznie ewidencjonowanych minut i konfigurowalnej bazy odniesienia; nie dowodzą wpływu AI. Koszty nieznane są rezerwowane zachowawczo; zakres kosztów obejmuje analizy Service Desk, bez Playgroundu i innych klientów API.")
