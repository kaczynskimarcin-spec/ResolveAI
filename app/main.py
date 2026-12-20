from typing import Annotated
from hashlib import sha256
import json
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_session
from app.automation import router as automation_router
from app.desk_models import TicketSubmission
from app.desk import ASSETS as DESK_ASSETS, router as desk_router
from app.local_security import local_only
from app.models import TicketRecord
from app.playground import ASSETS, router as playground_router
from app.schemas import Ticket, TicketCreate, TicketUpdate
from app.services.desk_support import audit, now, touch
from app.services.automation import enqueue
from app.portal import ASSETS as PORTAL_ASSETS, router as portal_router, operator_touch
from app.services import sla
from app.itsm import router as itsm_router

app = FastAPI()


@app.exception_handler(SQLAlchemyError)
async def database_unavailable(request, error):
    # Do not expose SQL, parameters, connection URLs or secrets to the browser.
    return JSONResponse({"detail": "Baza danych jest chwilowo niedostępna. Nie ponowiono operacji."}, status_code=503)


app.middleware("http")(local_only)
app.include_router(desk_router)
app.include_router(automation_router)
app.include_router(portal_router)
app.include_router(itsm_router)
app.mount("/portal/assets", StaticFiles(directory=PORTAL_ASSETS), name="portal_assets")
app.mount("/desk/assets", StaticFiles(directory=DESK_ASSETS), name="desk_assets")
app.include_router(playground_router)
app.mount("/playground/assets", StaticFiles(directory=ASSETS), name="playground_assets")
DatabaseSession = Annotated[Session, Depends(get_session)]
TicketId = Annotated[int, Path(gt=0)]


def get_ticket_or_404(ticket_id: int, session: Session) -> TicketRecord:
    record = session.scalar(select(TicketRecord).where(TicketRecord.id == ticket_id).with_for_update())
    if record is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return record


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/tickets")
def get_tickets(session: DatabaseSession) -> list[Ticket]:
    records = session.scalars(select(TicketRecord).order_by(TicketRecord.id)).all()
    return [Ticket.model_validate(record) for record in records]


@app.post("/tickets", status_code=201)
def create_ticket(ticket: TicketCreate, session: DatabaseSession, idempotency_key: Annotated[UUID | None, Header()] = None) -> Ticket:
    fingerprint = sha256(json.dumps(ticket.model_dump(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if idempotency_key is not None:
        key = str(idempotency_key)
        session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": "ticket:" + key})
        submission = session.get(TicketSubmission, key)
        if submission:
            if submission.fingerprint != fingerprint:
                raise HTTPException(409, "Idempotency key already used for a different ticket")
            if submission.ticket_id is None:
                raise HTTPException(410, "Previously created ticket was deleted")
            original = session.scalar(select(TicketRecord).where(TicketRecord.id == submission.ticket_id).with_for_update())
            if original is None:
                raise HTTPException(410, "Previously created ticket was deleted")
            return Ticket.model_validate(original)
    record = TicketRecord(**ticket.model_dump())
    if ticket.status == "resolved":
        record.resolved_at = now()
    session.add(record)
    session.flush()
    if idempotency_key is not None:
        session.add(TicketSubmission(key=str(idempotency_key), fingerprint=fingerprint, ticket_id=record.id))
    enqueue(session, record)
    sla.start(session, record)
    audit(session, "ticket.created", record.id)
    session.commit()
    return Ticket.model_validate(record)


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: TicketId, session: DatabaseSession) -> Ticket:
    return Ticket.model_validate(get_ticket_or_404(ticket_id, session))


@app.patch("/tickets/{ticket_id}")
def update_ticket(ticket_id: TicketId, ticket: TicketUpdate, session: DatabaseSession) -> Ticket:
    record = get_ticket_or_404(ticket_id, session)
    for field, value in ticket.model_dump(exclude_unset=True).items():
        setattr(record, field, value)
    if ticket.model_fields_set:
        operator_touch(session, record)
        touch(record)
        audit(session, "ticket.updated", record.id, fields=sorted(ticket.model_fields_set))
    session.commit()
    return Ticket.model_validate(record)


@app.delete("/tickets/{ticket_id}", status_code=204)
def delete_ticket(ticket_id: TicketId, session: DatabaseSession) -> Response:
    record = get_ticket_or_404(ticket_id, session)
    audit(session, "ticket.deleted", record.id)
    session.delete(record)
    session.commit()
    return Response(status_code=204)
