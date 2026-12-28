"""Messages between the employee (portal) and the service desk. Never sent to AI."""
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, StrictBool, field_validator
from sqlalchemy import and_, select

from app.desk_models import TicketMessage
from app.desk_schemas import StrictModel
from app.models import TicketRecord
from app.services.desk_support import audit, now


class MessageInput(StrictModel):
    request_id: UUID
    body: str = Field(min_length=1, max_length=4000)

    @field_validator("body")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Message cannot be blank")
        return value.strip()


class ReplyInput(MessageInput):
    """The reply is also the resolution when the consultant closes the ticket with it."""
    resolve: StrictBool = False
    seen_messages: int | None = Field(default=None, ge=0)


def post(session, ticket, payload, author):
    """Add once per request_id; False means this is a repeated submission."""
    from app.auth import actor_context
    existing = session.get(TicketMessage, str(payload.request_id))
    if existing:
        if (existing.ticket_id, existing.author, existing.body) != (ticket.id, author, payload.body):
            raise HTTPException(409, "Identyfikator wysyłki ma inne dane.")
        return False
    identity = actor_context.get()
    actor = "usr:" + identity["id"] if identity else "local-consultant" if author == "consultant" else "employee"
    session.add(TicketMessage(id=str(payload.request_id), ticket_id=ticket.id, author=author, actor=actor, body=payload.body, created_at=now()))
    # The text stays in one place; the append-only audit records only the fact.
    audit(session, "message." + author, ticket.id, actor="local-consultant" if author == "consultant" else "employee")
    return True


def messages(session, ticket_id):
    return session.scalars(select(TicketMessage).where(TicketMessage.ticket_id == ticket_id).order_by(TicketMessage.created_at, TicketMessage.id)).all()


def awaiting():
    """SQL condition: open ticket whose last message came from the employee."""
    last = (select(TicketMessage.author).where(TicketMessage.ticket_id == TicketRecord.id)
            .order_by(TicketMessage.created_at.desc(), TicketMessage.id.desc()).limit(1).correlate(TicketRecord).scalar_subquery())
    return and_(TicketRecord.status != "resolved", last.is_not_distinct_from("employee"))
