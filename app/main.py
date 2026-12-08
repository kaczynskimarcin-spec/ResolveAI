from fastapi import FastAPI

from app.schemas import Ticket
from app.storage import tickets

app = FastAPI()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/tickets")
def get_tickets() -> list[Ticket]:
    return tickets


@app.post("/tickets", status_code=201)
def create_ticket(ticket: Ticket) -> Ticket:
    tickets.append(ticket)
    return ticket
