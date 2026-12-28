from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

Category = Literal["access", "network", "hardware", "software", "security", "other"]
Priority = Literal["low", "medium", "high"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class SettingsInput(StrictModel):
    system_prompt: str = Field(default="Analizuj zgłoszenia IT po polsku. Zwróć klasyfikację, priorytet, uzasadnienie i propozycję odpowiedzi opartą na dostarczonych źródłach. Jeśli wiedza jest niewystarczająca, skieruj do konsultanta.", min_length=1, max_length=8000)
    live_enabled: StrictBool = False
    auto_route: StrictBool = False
    automation_enabled: StrictBool = False
    automation_mock: StrictBool = True
    portal_live_enabled: StrictBool = False
    sla_enabled: StrictBool = False
    rag_mode: Literal["text", "hybrid_demo", "semantic_openai"] = "text"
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
    employee_visible: StrictBool = False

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


class RoutingFields(StrictModel):
    # Legacy aliases remain accepted. The first category is the primary one.
    category: Category | None = None
    categories: list[Category] = Field(default_factory=list, max_length=6)
    team_id: StrictInt | None = None
    primary_team_id: StrictInt | None = None
    supporting_team_ids: list[StrictInt] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def consistent_routing(self):
        if not self.categories:
            if self.category is None:
                raise ValueError("Provide at least one category")
            self.categories = [self.category]
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("Categories must be unique")
        if self.category is not None and self.category != self.categories[0]:
            raise ValueError("Legacy category must equal the first category")
        self.category = self.categories[0]
        if self.team_id is not None and self.primary_team_id is not None and self.team_id != self.primary_team_id:
            raise ValueError("Conflicting primary teams")
        self.primary_team_id = self.primary_team_id if self.primary_team_id is not None else self.team_id
        self.team_id = self.primary_team_id
        if len(set(self.supporting_team_ids)) != len(self.supporting_team_ids) or self.primary_team_id in self.supporting_team_ids:
            raise ValueError("Supporting teams must be unique and exclude the primary team")
        if self.supporting_team_ids and self.primary_team_id is None:
            raise ValueError("Supporting teams require a primary team")
        if any(value <= 0 for value in self.supporting_team_ids) or (self.primary_team_id is not None and self.primary_team_id <= 0):
            raise ValueError("Team IDs must be positive")
        return self


class AIRecommendation(RoutingFields):
    priority: Priority
    summary: str = Field(min_length=1, max_length=2000)
    proposed_response: str = Field(max_length=6000)
    confidence: float = Field(ge=0, le=1)
    requires_human: StrictBool
    reason: str = Field(min_length=1, max_length=2000)
    citations: list[int] = Field(max_length=3)


class ReviewRequest(StrictModel):
    decision: Literal["accept", "reject"]
    expected_revision: StrictInt = Field(ge=1)
    note: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def rejection_explained(self):
        if self.decision == "reject" and not self.note.strip():
            raise ValueError("Explain the rejection")
        return self


class WorkUpdate(RoutingFields):
    expected_revision: StrictInt = Field(ge=1)
    priority: Priority
    status: Literal["new", "in_progress", "resolved"]
    escalated: StrictBool
    escalation_reason: str = Field(default="", max_length=2000)
    add_handling_minutes: float = Field(default=0, ge=0, le=480)
    note: str = Field(default="", max_length=2000)
    record_response: StrictBool = False
