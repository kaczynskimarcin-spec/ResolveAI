from fastapi import FastAPI

from app.schemas import Ticket, TicketCreate
from app.storage import tickets, next_ticket_id

app = FastAPI()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/tickets")
def get_tickets() -> list[Ticket]:
    return tickets


@app.post("/tickets", status_code=201)
def create_ticket(ticket: TicketCreate) -> Ticket:
    new_ticket = Ticket(id=next_ticket_id(), **ticket.model_dump())
    tickets.append(new_ticket)
    return new_ticket
