"""Local employee portal. Browser capability is isolated from operator APIs, not SSO."""
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import Field, StrictBool, StrictInt
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.database import get_session
from app.desk_models import Analysis, KnowledgeDocument, PortalCase, SlaClock, Team, TicketWork
from app.desk_schemas import AIRecommendation, AnalysisRequest, SettingsInput, StrictModel
from app.models import TicketRecord
from app.services.desk_analysis import auto_triage, run_analysis, ticket_for_update
from app.services.desk_support import audit, digest, now, settings_record, sources_current, touch, work_record, self_service_candidate
from app.services import conversation, sla

router = APIRouter(prefix="/portal", tags=["employee-portal"])
DB = Annotated[Session, Depends(get_session)]
COOKIE = "resolveai_employee"
ASSETS = Path(__file__).parent / "static" / "portal"
CSP = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"


class Submission(StrictModel):
    request_id: UUID
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=20000)
    mock: StrictBool = True


class Decision(StrictModel):
    expected_revision: StrictInt = Field(ge=1)
    note: str = Field(default="", max_length=2000)


def owner(request):
    from app.config import environment
    if environment()=='pilot':
        identity=getattr(request.state,'identity',None)
        if not identity:raise HTTPException(401,'Zaloguj się do portalu.')
        return sha256(('user:'+identity['id']).encode()).hexdigest()
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(401, "Rozpocznij sesję portalu w tej przeglądarce.")
    return sha256(token.encode()).hexdigest()


@router.get("", include_in_schema=False)
def page():
    return FileResponse(ASSETS / "index.html", headers={"Content-Security-Policy": CSP})


@router.post("/api/session")
def start_session(request: Request, response: Response):
    from app.config import environment
    if environment()=='pilot':
        return {'ready':True,'edition':'pilot','authentication':'user-account'}
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", request.cookies.get(COOKIE, "")):
        response.set_cookie(COOKIE, secrets.token_urlsafe(32), httponly=True, samesite="strict", path="/portal", max_age=86400)
    return {"ready": True, "edition": "local-portfolio", "authentication": "browser-capability"}


def owned(session, case_id, request):
    case = session.get(PortalCase, str(case_id))
    if case is None or case.owner_hash != owner(request): raise HTTPException(404, "Sprawa nie istnieje w tej sesji.")
    return case


def safe_result(session, case, ticket):
    row = session.get(Analysis, case.analysis_id, populate_existing=True)
    if row is None or row.status != "completed" or row.review not in {"pending", "employee_confirmed"} or not row.result:
        return None
    settings = settings_record(session)
    value = SettingsInput.model_validate(settings.values)
    rec = AIRecommendation.model_validate(row.result)
    work = session.get(TicketWork, ticket.id)
    visible = all((doc := session.get(KnowledgeDocument, source["document_id"], populate_existing=True)) is not None and doc.employee_visible for source in row.sources)
    if (row.config_revision != settings.revision or (case.state != "confirmed" and (row.ticket_revision != ticket.revision or row.ticket_hash != digest(ticket)))
        or not visible or not sources_current(session, row.sources) or rec.requires_human
        or set(rec.categories) & {"security", "access"} or rec.confidence < value.confidence_threshold
        or not self_service_candidate(rec,row.sources,threshold=value.confidence_threshold) or (work and work.escalated)): return None
    return row


def case_view(session, case):
    ticket = session.get(TicketRecord, case.ticket_id) if case.ticket_id else None
    if ticket is None: return dict(id=case.id, state="unavailable", mock=case.mock)
    row = session.get(Analysis, case.analysis_id)
    work = session.get(TicketWork, ticket.id)
    team = session.get(Team, work.team_id) if work and work.team_id else None
    safe = safe_result(session, case, ticket) if case.state in {"open", "recommended", "confirmed"} else None
    state = case.state
    if state in {"open", "recommended"}:
        state = "recommended" if safe else "processing" if row is None or row.status == "running" else "handoff_required"
    return dict(id=case.id, ticket_id=ticket.id, title=ticket.title, description=ticket.description, revision=ticket.revision,
        state=state, ticket_status=ticket.status, mock=case.mock, team=team.name if team else None,
        answer=safe.result["proposed_response"] if safe else None,
        sources=[{key: source[key] for key in ("title", "excerpt", "version")} for source in safe.sources] if safe else [],
        messages=[dict(author=item.author, body=item.body, created_at=item.created_at) for item in conversation.messages(session, ticket.id)],
        sla=sla.view(session.get(SlaClock, ticket.id), ticket))


@router.get("/api/cases")
def cases(request: Request, session: DB):
    return [case_view(session, case) for case in session.scalars(select(PortalCase).where(PortalCase.owner_hash == owner(request)).order_by(PortalCase.created_at.desc()).limit(50))]


@router.get("/api/cases/{case_id}")
def detail(case_id: UUID, request: Request, session: DB):
    return case_view(session, owned(session, case_id, request))


@router.post("/api/cases", status_code=201)
def submit(payload: Submission, request: Request, session: DB):
    from app.config import ai_enabled, environment, paid_enabled
    operational=environment()=='pilot'
    if operational and payload.mock:raise HTTPException(422,'To środowisko wymaga rzeczywistej analizy AI.')
    identity = owner(request)
    settings = SettingsInput.model_validate(settings_record(session, lock=True).values)
    if not payload.title.strip() or not payload.description.strip(): raise HTTPException(422, "Podaj tytuł i opis.")
    ai_available=settings.portal_live_enabled and settings.live_enabled and paid_enabled()
    if not operational and not payload.mock and not ai_available: raise HTTPException(403, "Płatna samoobsługa jest wyłączona.")
    mock = payload.mock and not (ai_enabled() and ai_available)  # With --ai the server picks OpenAI, not the page.
    fingerprint = sha256(json.dumps(payload.model_dump(exclude={"request_id"}), sort_keys=True).encode()).hexdigest()
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": "portal:" + str(payload.request_id)})
    case = session.get(PortalCase, str(payload.request_id))
    if case:
        if case.owner_hash != identity: raise HTTPException(404, "Sprawa nie istnieje w tej sesji.")
        if case.fingerprint != fingerprint: raise HTTPException(409, "Identyfikator wysyłki ma inne dane.")
        return case_view(session, case)
    ticket = TicketRecord(title=payload.title, description=payload.description)
    session.add(ticket); session.flush()
    case = PortalCase(id=str(payload.request_id), owner_hash=identity, fingerprint=fingerprint, ticket_id=ticket.id,
        analysis_id=str(uuid5(NAMESPACE_URL, "resolveai:portal:" + str(payload.request_id))), state="open", mock=mock, consultant_involved=False)
    session.add(case); sla.start(session, ticket)
    audit(session, "portal.submitted", ticket.id, actor="employee", case_id=case.id, mock=case.mock)
    session.commit()
    if operational and not ai_available:
        ticket=ticket_for_update(session,case.ticket_id)
        handoff(session,case,ticket,'Analiza AI jest wstrzymana. Zgłoszenie przyjęto do obsługi konsultanta.')
        session.commit()
        return case_view(session,case)
    try:
        run_analysis(session, ticket.id, AnalysisRequest(request_id=case.analysis_id, expected_revision=ticket.revision, mock=case.mock), portal=True)
    except HTTPException:
        session.rollback()  # No SDK retry; a durable case remains available for escalation.
    settings_record(session, lock=True)
    ticket = ticket_for_update(session, case.ticket_id)
    case = session.get(PortalCase, case.id, populate_existing=True, with_for_update=True)
    if case.state == "open" and ticket.status != "resolved":
        auto_triage(session, ticket, session.get(Analysis, case.analysis_id, populate_existing=True))
        if safe_result(session, case, ticket):
            case.state = "recommended"
            sla.record_response(session, ticket, actor="portal-recommendation")
        else: handoff(session, case, ticket, "Brak bezpiecznej rekomendacji samoobsługi.")
    session.commit()
    return case_view(session, case)


def handoff(session, case, ticket, reason):
    if case.state == "escalated": return
    sla.escalate(session, ticket, reason, actor="portal-policy")
    case.state = "escalated"
    row = session.get(Analysis, case.analysis_id)
    if row and row.status == "completed" and row.review == "pending":
        row.ticket_revision = ticket.revision
        if row.metrics.get("triaged"): row.review = "auto_applied"  # Nothing left to accept.
    audit(session, "portal.escalated", ticket.id, actor="employee", reason=reason[:2000], mock=case.mock)


@router.post("/api/cases/{case_id}/messages", status_code=201)
def write(case_id: UUID, payload: conversation.MessageInput, request: Request, session: DB):
    case = owned(session, case_id, request)
    settings_record(session, lock=True)
    if case.ticket_id is None: raise HTTPException(410, "Zgłoszenie zostało usunięte.")
    ticket = session.scalar(select(TicketRecord).where(TicketRecord.id == case.ticket_id).with_for_update().execution_options(populate_existing=True))
    if ticket is None: raise HTTPException(410, "Zgłoszenie zostało usunięte.")
    case = session.get(PortalCase, case.id, populate_existing=True, with_for_update=True)
    if conversation.post(session, ticket, payload, "employee"):
        if ticket.status == "resolved":
            # Writing about a closed case means the problem is back.
            ticket.status, case.confirmed_at = "in_progress", None
            if case.state == "escalated": touch(ticket)
            else: handoff(session, case, ticket, "Pracownik ponownie otworzył sprawę.")
            audit(session, "portal.reopened", ticket.id, actor="employee", mock=case.mock)
        else: handoff(session, case, ticket, "Pracownik napisał do konsultanta.")
    session.commit()
    return case_view(session, case)


@router.post("/api/cases/{case_id}/{decision}")
def decide(case_id: UUID, decision: str, payload: Decision, request: Request, session: DB):
    case = owned(session, case_id, request)
    if decision not in {"confirm", "escalate"}: raise HTTPException(404, "Nieznana operacja.")
    settings_record(session, lock=True)
    if case.ticket_id is None: raise HTTPException(410, "Zgłoszenie zostało usunięte.")
    ticket = ticket_for_update(session, case.ticket_id)
    case = session.get(PortalCase, case.id, populate_existing=True, with_for_update=True)
    if (decision == "confirm" and case.state == "confirmed") or (decision == "escalate" and case.state == "escalated"):
        return case_view(session, case)
    if ticket.revision != payload.expected_revision: raise HTTPException(409, "Zgłoszenie zmieniono. Odśwież sprawę.")
    if decision == "confirm":
        row = safe_result(session, case, ticket)
        if case.state not in {"open", "recommended"} or ticket.status == "resolved" or row is None:
            raise HTTPException(409, "Rekomendacja wymaga konsultanta lub jest nieaktualna.")
        case.state, case.confirmed_at = "confirmed", now()
        ticket.status = "resolved"; touch(ticket)
        row.review = "employee_confirmed"
        audit(session, "portal.confirmed", ticket.id, actor="employee", mock=case.mock, consultant_involved=case.consultant_involved)
    else:
        if case.state == "confirmed" or ticket.status == "resolved": raise HTTPException(409, "Sprawa jest już zakończona.")
        handoff(session, case, ticket, payload.note.strip() or "Pracownik nie rozwiązał problemu.")
    session.commit()
    return case_view(session, case)


def recover(session):
    """n8n recovery after a stopped HTTP worker; never retries the SDK."""
    settings_record(session, lock=True)
    ids = session.scalars(select(PortalCase.id).where(PortalCase.state == "open", PortalCase.created_at < now() - timedelta(minutes=2)).limit(50)).all()
    for case_id in ids:
        case = session.get(PortalCase, case_id)
        ticket = session.get(TicketRecord, case.ticket_id, with_for_update=True) if case.ticket_id else None
        if ticket and ticket.status != "resolved":
            auto_triage(session, ticket, session.get(Analysis, case.analysis_id, populate_existing=True))
            if safe_result(session, case, ticket):
                case.state = "recommended"
                sla.record_response(session, ticket, actor="portal-recovery")
            else: handoff(session, case, ticket, "Przerwana lub nieaktualna samoobsługa; bez ponawiania API.")
    session.commit()


def operator_touch(session, ticket):
    case = session.scalar(select(PortalCase).where(PortalCase.ticket_id == ticket.id))
    if case:
        case.consultant_involved = True
        if ticket.status == "resolved" and case.state != "confirmed": case.state = "operator_resolved"
        elif ticket.status != "resolved" and case.state == "confirmed":
            case.state = "escalated"
            audit(session, "portal.reopened", ticket.id, actor="local-consultant", mock=case.mock)
