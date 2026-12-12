from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_session
from app.models import TicketRecord
from app.schemas import Ticket, TicketCreate

app = FastAPI()
DatabaseSession = Annotated[Session, Depends(get_session)]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/tickets")
def get_tickets(session: DatabaseSession) -> list[Ticket]:
    records = session.scalars(select(TicketRecord).order_by(TicketRecord.id)).all()
    return [Ticket.model_validate(record) for record in records]


@app.post("/tickets", status_code=201)
def create_ticket(ticket: TicketCreate, session: DatabaseSession) -> Ticket:
    record = TicketRecord(**ticket.model_dump())
    session.add(record)
    session.commit()
    return Ticket.model_validate(record)
