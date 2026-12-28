"""Local RAG, audit helpers and ticket versioning. No network calls."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
import unicodedata

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.desk_models import Analysis, AuditEvent, DeskSettings, KnowledgeChunk, KnowledgeDocument, TicketWork
from app.desk_schemas import SettingsInput


def now():
    return datetime.now(timezone.utc)


def audit(session, action, ticket_id=None, *, actor="local-consultant", **details):
    from app.auth import actor_context
    identity=actor_context.get()
    if identity and actor in {'local-consultant','employee'}:
        actor='usr:'+identity['id']
        details=dict(details,actor_role=identity['role'])
    session.add(AuditEvent(action=action, ticket_id=ticket_id, actor=actor, details=details))


def touch(ticket):
    ticket.revision += 1
    ticket.updated_at = now()
    ticket.resolved_at = (ticket.resolved_at or now()) if ticket.status == "resolved" else None


def carry_recommendation(session, ticket, previous_revision, *, reclassified=False):
    """After touch(): a pending recommendation survives a status, SLA or escalation change.

    When a person sets the category, team or priority, their decision wins and the recommendation expires.
    """
    for row in session.scalars(select(Analysis).where(Analysis.ticket_id == ticket.id, Analysis.status == "completed",
            Analysis.review == "pending", Analysis.ticket_revision == previous_revision)):
        if reclassified: row.review = "stale"
        else: row.ticket_revision, row.ticket_hash = ticket.revision, digest(ticket)


def digest(ticket):
    return sha256(json.dumps([ticket.title, ticket.description, ticket.status, ticket.priority], ensure_ascii=False).encode()).hexdigest()


def settings_record(session, *, lock=False):
    from app.config import environment
    defaults=SettingsInput(automation_mock=False,daily_budget_usd=0,request_cap_usd=0) if environment()=='pilot' else SettingsInput()
    session.execute(insert(DeskSettings).values(id=1, revision=1, values=defaults.model_dump()).on_conflict_do_nothing())
    query = select(DeskSettings).where(DeskSettings.id == 1)
    return session.scalar(query.with_for_update() if lock else query)


def work_record(session, ticket_id):
    record = session.get(TicketWork, ticket_id)
    if record is None:
        record = TicketWork(ticket_id=ticket_id, category="other", escalated=False, escalation_reason="", handling_minutes=0)
        session.add(record)
    return record


def redact(text):
    # Defense in depth, not a DLP guarantee: users must not submit confidential secrets.
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{16,}\b", "[REDACTED_KEY]", text)
    text = re.sub(r"(?i)\b(password|passwd|hasło|haslo|api[_ -]?key|token|secret)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    return re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[REDACTED_EMAIL]", text)


def self_service_candidate(recommendation, sources, *, threshold=.9):
    """Conservative evidence gate: triage/handoff and data collection are not resolution.

    Only explicitly approved employee procedures, cited concrete steps and their success
    check count. Missing/truncated/legacy procedures fail closed, without another model call.
    This is an eligibility check, never proof that the employee solved the issue.
    """
    if (recommendation.requires_human or recommendation.priority=='high' or recommendation.confidence < threshold
        or set(recommendation.categories) & {'security','access'} or not recommendation.citations):
        return False
    def normalized(value):
        return ' '.join(unicodedata.normalize('NFKC',value).casefold().split())
    response=normalized(recommendation.proposed_response)
    response_steps={normalized(step) for step in re.findall(r'^\s*\d+[.)]\s+(.+)$',recommendation.proposed_response,re.M)}
    for source in sources:
        if source['chunk_id'] not in recommendation.citations: continue
        excerpt=source['excerpt']
        if not re.search(r'^Samoobsługa: TAK\.$',excerpt,re.M): continue
        if not re.search(r'^Przerwij',excerpt,re.M): continue
        procedure=re.search(r'^Kroki pracownika:\s*\n(.*?)^Weryfikacja:\s*(.+)$',excerpt,re.M|re.S)
        if not procedure: continue
        steps=re.findall(r'^\d+\.\s+(.+)$',procedure[1],re.M)
        verification=procedure[2].splitlines()[0].strip()
        # Two actual, source-backed actions plus a source-backed success check.
        # Requiring verbatim procedure text avoids interpreting a handoff as an action.
        if (len(steps)>=2 and len(verification)>=15 and normalized(verification) in response
            and sum(normalized(step) in response_steps for step in steps)>=2):
            return True
    return False


def index_document(session, document):
    session.flush()
    session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id))
    if document.active:
        for offset in range(0, len(document.content), 1200):
            session.add(KnowledgeChunk(document_id=document.id, title=document.title,
                                       content=document.content[offset:offset + 1500], version=document.version))


def retrieve(session, text, *, employee_only=False, mode="text", document_ids=None):
    if mode == "semantic_openai":
        from app.services.openai_embeddings import cached_search
        return cached_search(session, text, employee_only=employee_only, document_ids=document_ids)
    stop = {"nie", "jest", "się", "sie", "oraz", "dla", "the", "and", "with", "mam", "jak", "proszę", "proszę", "zgłoszenie"}
    terms = list(dict.fromkeys(word.lower() for word in re.findall(r"[^\W\d_]{3,}", redact(text))))
    terms = [term for term in terms if term not in stop][:24]
    if not terms:
        return []
    query = func.to_tsquery("simple", " | ".join(terms))
    audience = KnowledgeDocument.employee_visible.is_(True) if employee_only else True
    corpus = KnowledgeDocument.id.in_(document_ids) if document_ids is not None else True
    rows = session.scalars(select(KnowledgeChunk).join(KnowledgeDocument)
                           .where(KnowledgeDocument.active.is_(True), audience, corpus, KnowledgeChunk.search_vector.op("@@")(query))
                           .order_by(func.ts_rank_cd(KnowledgeChunk.search_vector, query).desc(), KnowledgeChunk.id)
                           .limit(3)).all()
    if mode == "hybrid_demo":
        from app.services.semantic_search import hybrid_rows
        rows = hybrid_rows(session, text, rows, employee_only=employee_only, document_ids=document_ids)
    return [dict(chunk_id=row.id, document_id=row.document_id, title=redact(row.title), version=row.version,
                 excerpt=redact(row.content)) for row in rows]


def sources_current(session, sources):
    for source in sources:
        document = session.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == source["document_id"])
                                  .with_for_update(read=True).execution_options(populate_existing=True))
        if document is None or not document.active or document.version != source["version"]:
            return False
    return True
