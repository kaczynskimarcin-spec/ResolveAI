"""UTC elapsed-time SLAs, immutable per-ticket deadlines and idempotent escalation."""
from datetime import timedelta

from sqlalchemy import and_, case, or_, select

from app.desk_models import PortalCase, SlaClock, SlaPolicy, Team
from app.desk_schemas import SettingsInput
from app.models import TicketRecord
from app.services.desk_support import audit, carry_recommendation, now, settings_record, touch, work_record

DEFAULTS = {"high": (15, 240), "medium": (60, 480), "low": (240, 1440)}


def policies(session):
    stored = {row.priority: row for row in session.scalars(select(SlaPolicy))}
    return [dict(priority=key, response_minutes=stored[key].response_minutes if key in stored else values[0],
                 resolution_minutes=stored[key].resolution_minutes if key in stored else values[1]) for key, values in DEFAULTS.items()]


def start(session, ticket):
    if ticket.status == "resolved" or not SettingsInput.model_validate(settings_record(session).values).sla_enabled:
        return
    policy = next(item for item in policies(session) if item["priority"] == ticket.priority)
    anchor = ticket.created_at or now()
    session.add(SlaClock(ticket_id=ticket.id, policy_snapshot=policy,
        response_due=anchor + timedelta(minutes=policy["response_minutes"]),
        resolution_due=anchor + timedelta(minutes=policy["resolution_minutes"])))
    audit(session, "sla.started", ticket.id, policy=policy)


def retarget(session, ticket):
    """Initial triage may change the priority. The deadline then follows it, still counted from submission."""
    clock = session.get(SlaClock, ticket.id, with_for_update=True)
    if clock is None or clock.first_response_at or clock.response_breached_at or clock.resolution_breached_at or clock.policy_snapshot["priority"] == ticket.priority:
        return
    policy = next(item for item in policies(session) if item["priority"] == ticket.priority)
    anchor = clock.response_due - timedelta(minutes=clock.policy_snapshot["response_minutes"])
    clock.policy_snapshot = policy
    clock.response_due = anchor + timedelta(minutes=policy["response_minutes"])
    clock.resolution_due = anchor + timedelta(minutes=policy["resolution_minutes"])
    audit(session, "sla.retargeted", ticket.id, actor="sla-policy", policy=policy)


def record_response(session, ticket, *, actor="local-consultant"):
    clock = session.get(SlaClock, ticket.id, with_for_update=True)
    if clock and clock.first_response_at is None:
        clock.first_response_at = now()
        audit(session, "sla.first_response", ticket.id, actor=actor)


def late():
    """SQL condition: open work past its response or resolution deadline."""
    return and_(TicketRecord.status != "resolved", or_(SlaClock.resolution_due < now(),
        and_(SlaClock.first_response_at.is_(None), SlaClock.response_due < now())))


def next_due():
    """SQL value: the deadline that comes first, the response one until somebody replies."""
    return case((SlaClock.first_response_at.is_(None), SlaClock.response_due), else_=SlaClock.resolution_due)


def view(clock, ticket, *, at=None):
    if clock is None: return None
    instant = at or now()
    response_late = (clock.first_response_at or (ticket.resolved_at if ticket.status == "resolved" else None) or instant) > clock.response_due
    resolution_end = ticket.resolved_at if ticket.status == "resolved" else instant
    resolution_late = resolution_end is not None and resolution_end > clock.resolution_due
    return dict(response_due=clock.response_due, resolution_due=clock.resolution_due,
        first_response_at=clock.first_response_at, response_breached=bool(clock.response_breached_at) or response_late,
        resolution_breached=bool(clock.resolution_breached_at) or resolution_late,
        response_pending=clock.first_response_at is None and ticket.status != "resolved",
        resolution_pending=ticket.status != "resolved", policy=clock.policy_snapshot)


def sweep(session, *, limit=100):
    config = settings_record(session, lock=True)
    if not SettingsInput.model_validate(config.values).sla_enabled:
        session.commit(); return 0
    instant = now()
    query = select(TicketRecord, SlaClock).join(SlaClock).where(or_(
        and_(SlaClock.response_breached_at.is_(None), SlaClock.response_due < instant,
             or_(and_(SlaClock.first_response_at.is_(None), TicketRecord.status != "resolved"), SlaClock.first_response_at > SlaClock.response_due)),
        and_(SlaClock.resolution_breached_at.is_(None), SlaClock.resolution_due < instant,
             or_(TicketRecord.status != "resolved", TicketRecord.resolved_at > SlaClock.resolution_due))))
    rows = session.execute(query.order_by(SlaClock.resolution_due).limit(limit).with_for_update(skip_locked=True)).all()
    for ticket, clock in rows:
        changed = []
        for kind in ("response", "resolution"):
            data = view(clock, ticket, at=instant)
            if data[kind + "_breached"] and getattr(clock, kind + "_breached_at") is None:
                setattr(clock, kind + "_breached_at", getattr(clock, kind + "_due"))
                changed.append(kind)
                audit(session, "sla.breached", ticket.id, actor="sla-policy", kind=kind)
        if changed and ticket.status != "resolved":
            escalate(session, ticket, "SLA: przekroczony termin " + ", ".join(changed), actor="sla-policy")
    session.commit()
    return len(rows)


def escalate(session, ticket, reason, *, actor):
    work = work_record(session, ticket.id)
    work.escalated = True
    work.escalation_reason = reason[:2000]
    portal = session.scalar(select(PortalCase).where(PortalCase.ticket_id == ticket.id))
    if portal and portal.state in {"open", "recommended"}: portal.state = "escalated"
    if work.team_id is None:
        l1 = next((team for team in session.scalars(select(Team).where(Team.active.is_(True)).order_by(Team.id))
                   if "service desk" in team.name.lower() or "l1" in team.name.lower()), None)
        work.team_id = l1.id if l1 else None
    revision = ticket.revision
    touch(ticket)
    carry_recommendation(session, ticket, revision)
    audit(session, "ticket.escalated", ticket.id, actor=actor, reason=reason[:2000])
