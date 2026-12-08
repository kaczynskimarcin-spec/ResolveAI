from typing import Literal

from pydantic import BaseModel, Field


class TicketCreate(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1)
    status: Literal["new", "in_progress", "resolved"] = "new"
    priority: Literal["low", "medium", "high"] = "medium"


class Ticket(TicketCreate):
    id: int = Field(gt=0)
