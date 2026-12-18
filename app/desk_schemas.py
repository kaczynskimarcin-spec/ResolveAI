from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

Category = Literal["access", "network", "hardware", "software", "security", "other"]
Priority = Literal["low", "medium", "high"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class SettingsInput(StrictModel):
    system_prompt: str = Field(default="Analizuj zgłoszenia IT po polsku. Zwróć klasyfikację, priorytet, uzasadnienie i propozycję odpowiedzi opartą na dostarczonych źródłach. Jeśli wiedza jest niewystarczająca, skieruj do konsultanta.", min_length=1, max_length=8000)
    live_enabled: StrictBool = False
    auto_route: StrictBool = False
    confidence_threshold: float = Field(default=0.9, ge=0.8, le=1)
    max_output_tokens: StrictInt = Field(default=1200, ge=256, le=4096)
    daily_budget_usd: float = Field(default=1, ge=0, le=100)
    request_cap_usd: float = Field(default=0.03, ge=0, le=1)
    baseline_minutes: float = Field(default=0, ge=0, le=480)
    hourly_cost_usd: float = Field(default=0, ge=0, le=1000)


class SettingsUpdate(SettingsInput):
    revision: StrictInt = Field(ge=1)


class TeamInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    active: StrictBool = True


class DocumentInput(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=50000)
    active: StrictBool = True

    @field_validator("title", "content")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Text cannot be blank")
        return value


class DocumentUpdate(DocumentInput):
    version: StrictInt = Field(ge=1)


class AnalysisRequest(StrictModel):
    request_id: UUID
    expected_revision: StrictInt = Field(ge=1)
    mock: StrictBool = True


class AIRecommendation(StrictModel):
    category: Category
    priority: Priority
    team_id: int | None
    summary: str = Field(min_length=1, max_length=2000)
    proposed_response: str = Field(max_length=6000)
    confidence: float = Field(ge=0, le=1)
    requires_human: StrictBool
    reason: str = Field(min_length=1, max_length=2000)
    citations: list[int] = Field(max_length=3)


class ReviewRequest(StrictModel):
    decision: Literal["accept", "reject"]
    expected_revision: StrictInt = Field(ge=1)
    note: str = Field(min_length=1, max_length=2000)


class WorkUpdate(StrictModel):
    expected_revision: StrictInt = Field(ge=1)
    category: Category
    team_id: StrictInt | None
    priority: Priority
    status: Literal["new", "in_progress", "resolved"]
    escalated: StrictBool
    escalation_reason: str = Field(default="", max_length=2000)
    add_handling_minutes: float = Field(default=0, ge=0, le=480)
    note: str = Field(min_length=1, max_length=2000)
