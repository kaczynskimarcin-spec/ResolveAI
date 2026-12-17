from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.json_schema import SkipJsonSchema


class TicketCreate(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1)
    status: Literal["new", "in_progress", "resolved"] = "new"
    priority: Literal["low", "medium", "high"] = "medium"


class TicketUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | SkipJsonSchema[None] = Field(default=None, min_length=1, max_length=100)
    description: str | SkipJsonSchema[None] = Field(default=None, min_length=1)
    status: Literal["new", "in_progress", "resolved"] | SkipJsonSchema[None] = None
    priority: Literal["low", "medium", "high"] | SkipJsonSchema[None] = None

    @field_validator("title", "description", "status", "priority", mode="before")
    @classmethod
    def reject_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Field may be omitted, but cannot be null.")
        return value


class Ticket(TicketCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(gt=0)
