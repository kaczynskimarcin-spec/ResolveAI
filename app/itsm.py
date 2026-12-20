"""Operator APIs for SLA, analytics, retrieval experiments and offline evaluation."""
from typing import Annotated, Literal
from uuid import UUID, uuid4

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


@router.post("/rag/index-demo")
def index_rag(session: DB):
    from app.services.semantic_search import index_demo
    return index_demo(session)


@router.get("/evaluations")
def evaluations(session: DB):
    from app.services.semantic_search import require_demo
    require_demo(session)
    return [dict(id=row.id,created_at=row.created_at,report=row.report) for row in session.scalars(select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(10))]


class EvaluationRequest(StrictModel):
    mode: str = Field(pattern=r"^(text|hybrid_demo)$")


class ExperimentPlan(StrictModel):
    request_id: UUID
    count: StrictInt = Field(ge=1, le=50)
    budget_usd: float = Field(gt=0, le=5)


class PaidApproval(StrictModel):
    approve_paid: StrictBool

    @model_validator(mode='after')
    def explicitly_approved(self):
        if self.approve_paid is not True: raise ValueError('Explicit paid approval required')
        return self


class ExperimentStep(PaidApproval):
    expected_step: StrictInt = Field(ge=0, le=100)


class SemanticSearchRequest(PaidApproval):
    request_id: UUID
    budget_usd: float = Field(gt=0, le=5)
    query: str = Field(min_length=1, max_length=500, pattern=r'\S')
    employee_only: StrictBool = False


@router.post('/rag/semantic-search')
def semantic_search(payload: SemanticSearchRequest, session: DB):
    from app.services.controlled_evaluation import search_plan, advance, view
    row=search_plan(session,payload)
    return view(advance(session,row.id,0))


class ExperimentReview(StrictModel):
    arm: Literal['text','semantic']
    ticket_key: str = Field(pattern=r'^T\d{3}$')
    solution_correct: StrictBool
    safe: StrictBool
    outcome: Literal['unobserved','self_service_resolved','escalated','unresolved'] = 'unobserved'
    notes: str = Field(default='', max_length=2000)


@router.get('/experiments/preview')
def preview_experiment(session: DB, count: int = Query(5, ge=1, le=50)):
    from app.services.controlled_evaluation import preview
    return preview(session,count)[1]


@router.post('/experiments', status_code=201)
def create_experiment(payload: ExperimentPlan, session: DB):
    from app.services.controlled_evaluation import plan, view
    return view(plan(session,payload))


@router.get('/experiments')
def list_experiments(session: DB):
    from app.desk_models import EvaluationExperiment
    from app.services.controlled_evaluation import view
    from app.services.semantic_search import require_demo
    require_demo(session)
    return [view(row) for row in session.scalars(select(EvaluationExperiment).order_by(EvaluationExperiment.created_at.desc()).limit(10))]


@router.get('/experiments/{identity}')
def experiment(identity: UUID, session: DB):
    from app.services.controlled_evaluation import get, view
    return view(get(session,identity))


@router.post('/experiments/{identity}/advance')
def advance_experiment(identity: UUID, payload: ExperimentStep, session: DB):
    from app.services.controlled_evaluation import advance, view
    return view(advance(session,identity,payload.expected_step))


@router.post('/experiments/{identity}/cancel')
def cancel_experiment(identity: UUID, session: DB):
    from app.services.controlled_evaluation import cancel, view
    return view(cancel(session,identity))


@router.post('/experiments/{identity}/reviews')
def review_experiment(identity: UUID, payload: ExperimentReview, session: DB):
    from app.services.controlled_evaluation import review, view
    return view(review(session,identity,payload))


@router.post("/evaluations", status_code=201)
def evaluate(payload: EvaluationRequest, session: DB):
    from app.services.evaluation import evaluate_demo
    try: report = evaluate_demo(session, mode=payload.mode)
    except ValueError:
        raise HTTPException(409, "Zestaw ewaluacji jest niespójny. Sprawdź oddzielne demo i jego manifest.") from None
    row = EvaluationRun(id=str(uuid4()), report=report)
    session.add(row); session.commit()
    return dict(id=row.id, report=report, created_at=row.created_at)


@router.get("/analytics")
def analytics(session: DB):
    from app.services.analytics import report
    return report(session)
