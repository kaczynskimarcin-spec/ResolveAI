from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.automation_security import require_automation
from app.database import get_session
from app.services import automation

router = APIRouter(prefix="/desk/api/automation", tags=["automation"], dependencies=[Depends(require_automation)])
DB = Annotated[Session, Depends(get_session)]


class LeaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lease_token: UUID


class FinishInput(LeaseInput):
    decision: Literal["route", "escalate"]


@router.post("/jobs/claim")
def claim(session: DB):
    return automation.claim(session)


@router.post("/jobs/{job_id}/analyze")
def analyze(job_id: UUID, payload: LeaseInput, session: DB):
    return automation.analyze(session, str(job_id), str(payload.lease_token))


@router.post("/jobs/{job_id}/finish")
def finish(job_id: UUID, payload: FinishInput, session: DB):
    return automation.finish(session, str(job_id), str(payload.lease_token), payload.decision)
