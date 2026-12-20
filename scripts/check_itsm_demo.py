"""Real local demo smoke test: portal, SLA and n8n; never enables paid AI."""
from http.cookiejar import CookieJar
import json
import time
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from uuid import uuid4

BASE='http://127.0.0.1:8001'
OPENER=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))


def call(method,path,body=None,headers=None):
    request=Request(BASE+path,method=method,data=json.dumps(body).encode() if body is not None else None,headers=headers or {})
    if body is not None: request.add_header('Content-Type','application/json')
    with OPENER.open(request,timeout=40) as response: return json.load(response)


def wait(check,label):
    deadline=time.monotonic()+100
    while time.monotonic()<deadline:
        if check(): return
        time.sleep(1)
    raise RuntimeError(label)


def main():
    overview=call('GET','/desk/api/overview')
    settings=call('GET','/desk/api/settings')
    if overview.get('data_scope')!='demo' or not overview.get('synthetic'): raise RuntimeError('Demo required')
    if settings['live_enabled'] or settings['portal_live_enabled'] or not settings['automation_mock'] or settings['daily_budget_usd'] or settings['request_cap_usd']:
        raise RuntimeError('Paid API must remain blocked')
    call('POST','/portal/api/session')
    payload=dict(request_id=str(uuid4()),title='[DEMO SELF-SERVICE] VPN timeout',description='VPN nie laczy, zwykle strony Internet dzialaja.',mock=True)
    case=call('POST','/portal/api/cases',payload)
    assert case['state']=='recommended' and case['mock'] is True
    assert call('POST','/portal/api/cases',payload)['ticket_id']==case['ticket_id']
    closed=call('POST',f"/portal/api/cases/{case['id']}/confirm",dict(expected_revision=case['revision']))
    assert closed['state']=='confirmed' and closed['ticket_status']=='resolved'
    risk=call('POST','/portal/api/cases',dict(request_id=str(uuid4()),title='[DEMO] Podejrzane MFA VPN',description='Podejrzane MFA bez inicjowania logowania.',mock=True))
    assert risk['state']=='escalated' and risk['answer'] is None
    try: call('POST','/portal/api/cases',dict(payload,request_id=str(uuid4()),mock=False))
    except HTTPError as error: assert error.code==403
    else: raise RuntimeError('Paid portal not blocked')
    key=str(uuid4())
    created=call('POST','/tickets',dict(title='[DEMO n8n ITSM] VPN i monitor',description='VPN timeout. Monitor stacji dokujacej nie dziala.'),{'Idempotency-Key':key})
    path=f"/desk/api/tickets/{created['id']}"
    wait(lambda: any(job['status']=='done' for job in call('GET',path)['automation']),'n8n did not route')
    detail=call('GET',path)
    assert len(detail['analyses'])==1 and detail['ticket']['supporting_team_ids']
    wait(lambda: any(item['title'].startswith('[DEMO SLA]') and item['response_breached'] and item['resolution_breached'] for item in call('GET','/desk/api/sla')['items']),'SLA sweep not visible')
    overdue=next(item for item in call('GET','/desk/api/sla')['items'] if item['title'].startswith('[DEMO SLA]'))
    sla_detail=call('GET',f"/desk/api/tickets/{overdue['ticket_id']}")
    assert sla_detail['ticket']['escalated'] and sum(event['action']=='sla.breached' for event in sla_detail['audit'])==2
    for mode in ('text','hybrid_demo'):
        report=call('POST','/desk/api/evaluations',dict(mode=mode))
        assert report['report']['synthetic'] and report['report']['metrics']['total_cases']==50
    data=call('GET','/desk/api/analytics')
    assert data['self_service']['mock']['employee_confirmed']>=1 and data['self_service']['live']['employee_confirmed']==0
    assert call('GET','/desk/api/overview')['ai_cost_usd']==0
    print('PASS: employee confirmation, risk escalation, submission deduplication, paid request blocked, real n8n multi-team routing, SLA monitoring, two evaluation modes and separate KPI cohorts. Cost: 0 USD.')


if __name__=='__main__':
    try: main()
    except Exception: raise SystemExit('ITSM demo verification failed. Inspect local demo history; no secrets printed.')
