from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_session
from app.models import TicketRecord
from app.playground import ASSETS, router as playground_router
from app.schemas import Ticket, TicketCreate, TicketUpdate

app = FastAPI()
app.include_router(playground_router)
app.mount("/playground/assets", StaticFiles(directory=ASSETS), name="playground_assets")
DatabaseSession = Annotated[Session, Depends(get_session)]
TicketId = Annotated[int, Path(gt=0)]


def get_ticket_or_404(ticket_id: int, session: Session) -> TicketRecord:
    record = session.get(TicketRecord, ticket_id)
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
def create_ticket(ticket: TicketCreate, session: DatabaseSession) -> Ticket:
    record = TicketRecord(**ticket.model_dump())
    session.add(record)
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
    session.commit()
    return Ticket.model_validate(record)


@app.delete("/tickets/{ticket_id}", status_code=204)
def delete_ticket(ticket_id: TicketId, session: DatabaseSession) -> Response:
    record = get_ticket_or_404(ticket_id, session)
    session.delete(record)
    session.commit()
    return Response(status_code=204)
