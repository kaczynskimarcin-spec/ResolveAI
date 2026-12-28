"""Explicit measurement scopes and separate live/mock self-service cohorts."""
from sqlalchemy import and_, case, func, or_, select

from app.desk_models import Analysis, AutomationJob, PortalCase, SlaClock, TicketWork
from app.desk_schemas import SettingsInput
from app.models import TicketRecord
from app.services.desk_support import now, settings_record


def percent(part,total): return round(100*part/total,2) if total else None


def report(session):
    database=session.get_bind().url.database or ''
    scope='demo' if database.startswith('resolveai_demo') else 'test' if '_test_' in database else 'operational'
    settings=SettingsInput.model_validate(settings_record(session).values)
    portal={}
    for mock,label in ((False,'live'),(True,'mock')):
        rows=session.execute(select(PortalCase.state,PortalCase.consultant_involved,func.count()).join(TicketRecord)
            .where(PortalCase.mock.is_(mock)).group_by(PortalCase.state,PortalCase.consultant_involved)).all()
        total=sum(count for _,_,count in rows)
        confirmed=sum(count for state,_,count in rows if state=='confirmed')
        unassisted=sum(count for state,human,count in rows if state=='confirmed' and not human)
        escalated=sum(count for state,_,count in rows if state=='escalated')
        minutes=unassisted*settings.baseline_minutes if settings.baseline_minutes else None
        gross=minutes*settings.hourly_cost_usd/60 if minutes is not None and settings.hourly_cost_usd else None
        committed=session.scalar(select(func.coalesce(func.sum(func.coalesce(Analysis.cost_usd,Analysis.reserved_usd)),0))
            .join(PortalCase,PortalCase.analysis_id==Analysis.id).where(PortalCase.mock.is_(mock)))
        portal[label]=dict(submitted=total,employee_confirmed=confirmed,confirmed_without_consultant=unassisted,escalated=escalated,
            confirmation_percent=percent(confirmed,total),unassisted_percent=percent(unassisted,total),
            estimated_avoided_l1_minutes=minutes,scenario_gross_savings_usd=gross,
            ai_committed_usd=committed,scenario_net_savings_usd=gross-committed if gross is not None else None)
    instant=now()
    active=TicketRecord.status!='resolved'
    response_observed=or_(SlaClock.first_response_at.is_not(None),and_(active,SlaClock.response_due<instant),
        TicketRecord.resolved_at>SlaClock.response_due)
    response_met=and_(SlaClock.first_response_at<=SlaClock.response_due,SlaClock.response_breached_at.is_(None))
    resolution_observed=or_(TicketRecord.resolved_at.is_not(None),and_(active,SlaClock.resolution_due<instant))
    resolution_met=and_(TicketRecord.resolved_at<=SlaClock.resolution_due,SlaClock.resolution_breached_at.is_(None))
    tracked,resp_total,resp_met,res_total,res_met,pending_response,pending_resolution=session.execute(select(
        func.count(),func.count().filter(response_observed),func.count().filter(response_met),
        func.count().filter(resolution_observed),func.count().filter(resolution_met),
        func.count().filter(active,SlaClock.first_response_at.is_(None),SlaClock.response_due<instant),
        func.count().filter(active,SlaClock.resolution_due<instant)).select_from(SlaClock).join(TicketRecord)).one()
    return dict(data_scope=scope,synthetic=scope!='operational',self_service=portal,
        sla=dict(tracked=tracked,response_measured=resp_total,response_met=resp_met,response_compliance_percent=percent(resp_met,resp_total),
            resolution_measured=res_total,resolution_met=res_met,resolution_compliance_percent=percent(res_met,res_total),
            overdue_response=pending_response,overdue_resolution=pending_resolution),
        automation=dict(pending=session.scalar(select(func.count()).select_from(AutomationJob).where(AutomationJob.status.not_in(('done','escalated','cancelled')))),
            failed_or_uncertain=session.scalar(select(func.count()).select_from(Analysis).where(Analysis.mock.is_(False),or_(Analysis.status=='running',Analysis.cost_usd.is_(None)))),
            fully_autonomous_resolutions=0),
        notes=['Self-service includes tickets confirmed by an employee, not autonomous AI closures.',
            'OpenAI and local-rule cohorts are separate; the sample database holds sample data only.',
            'Savings are scenario estimates, not measured causal savings; do not add them to existing handling-time savings.',
            'SLA uses elapsed UTC minutes, no business calendar or pauses; unmeasured outcomes remain excluded.'])
