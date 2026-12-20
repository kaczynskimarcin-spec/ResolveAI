"""Operator APIs for SLA, analytics, retrieval experiments and offline evaluation."""
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, StrictBool, StrictInt, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_session
from app.desk_models import EvaluationRun, SlaClock, SlaPolicy
from app.desk_schemas import Priority, SettingsInput, StrictModel
from app.models import TicketRecord
from app.services import sla
from app.services.desk_support import audit, settings_record

router = APIRouter(prefix="/desk/api", tags=["itsm"])
DB = Annotated[Session, Depends(get_session)]


class Policy(StrictModel):
    priority: Priority
    response_minutes: StrictInt = Field(ge=1, le=43200)
    resolution_minutes: StrictInt = Field(ge=1, le=43200)

    @model_validator(mode="after")
    def ordered(self):
        if self.resolution_minutes < self.response_minutes: raise ValueError("Resolution must follow response")
        return self


class Policies(StrictModel):
    revision: StrictInt = Field(ge=1)
    enabled: StrictBool
    policies: list[Policy] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def unique(self):
        if {policy.priority for policy in self.policies} != set(sla.DEFAULTS): raise ValueError("Provide all priorities once")
        return self


@router.get("/sla")
def get_sla(session: DB, limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
    config = settings_record(session)
    rows = session.execute(select(TicketRecord, SlaClock).join(SlaClock).order_by(SlaClock.resolution_due).limit(limit).offset(offset)).all()
    return dict(revision=config.revision, enabled=SettingsInput.model_validate(config.values).sla_enabled, policies=sla.policies(session),
        total=session.scalar(select(func.count()).select_from(SlaClock)), offset=offset,
        items=[dict(ticket_id=ticket.id, title=ticket.title, status=ticket.status, **sla.view(clock, ticket)) for ticket, clock in rows])


@router.put("/sla")
def update_sla(payload: Policies, session: DB):
    config = settings_record(session, lock=True)
    if config.revision != payload.revision: raise HTTPException(409, "Konfiguracja została zmieniona.")
    for policy in payload.policies:
        row = session.get(SlaPolicy, policy.priority)
        if row is None: session.add(SlaPolicy(**policy.model_dump()))
        else: row.response_minutes, row.resolution_minutes = policy.response_minutes, policy.resolution_minutes
    config.values = dict(config.values, sla_enabled=payload.enabled)
    config.revision += 1
    audit(session, "sla.policy_updated", policies=[policy.model_dump() for policy in payload.policies], enabled=payload.enabled)
    session.commit()
    return dict(revision=config.revision, enabled=payload.enabled, policies=sla.policies(session))


@router.post("/sla/sweep")
def sweep(session: DB):
    return {"processed": sla.sweep(session)}
