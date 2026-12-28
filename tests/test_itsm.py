"""Portal and SLA integration in disposable PostgreSQL. All SDK calls mocked."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import secrets
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select

import test_desk as fixture
from app.desk_models import Analysis, AuditEvent, PortalCase, SlaClock, SlaPolicy
from app.services.desk_support import now
from app.services.sla import sweep


class PortalSlaTests(unittest.TestCase):
    setUpClass = classmethod(fixture.DeskTests.setUpClass.__func__)
    stop = classmethod(fixture.DeskTests.stop.__func__)
    request = classmethod(fixture.DeskTests.request.__func__)
    settings = fixture.DeskTests.settings

    def setUp(self):
        fixture.DeskTests.setUp(self)
        with self.sessions() as session:
            session.query(SlaPolicy).delete(); session.commit()
        self.cookie = {"Cookie": "resolveai_employee=" + secrets.token_urlsafe(32)}
        from scripts.prepare_itsm_demo import SELF_SERVICE_ARTICLES
        status, _ = self.request("PUT", f"/desk/api/knowledge/{self.document['id']}",
            dict(title="VPN", content=SELF_SERVICE_ARTICLES['KB05'][1], active=True, employee_visible=True, version=1))
        self.assertEqual(status, 200)
        self.request("POST", "/desk/api/teams", {"name": "Service Desk L1"})

    def portal(self, title="VPN polaczenie", key=None, **changes):
        payload = dict(request_id=key or str(uuid4()), title=title, description="VPN timeout.", mock=True)
        payload.update(changes)
        return self.request("POST", "/portal/api/cases", payload, self.cookie)

    def decision(self, case, action):
        return self.request("POST", f"/portal/api/cases/{case['id']}/{action}", {"expected_revision": case["revision"]}, self.cookie)

    def test_portal_rag_confirmation_is_free_and_not_consultant_work(self):
        self.settings(sla_enabled=True)
        status, case = self.portal()
        self.assertEqual((status, case["state"]), (201, "recommended"))
        self.assertIn("Kroki pracownika:", case["answer"]); self.assertNotIn("MOCK", case["answer"])
        self.assertTrue(case["sources"])
        status, confirmed = self.decision(case, "confirm")
        self.assertEqual((status, confirmed["state"], confirmed["ticket_status"]), (200, "confirmed", "resolved"))
        self.assertEqual(self.decision(case, "confirm")[0], 200)
        self.generate.assert_not_called()
        self.assertEqual(self.request("GET", "/desk/api/overview")[1]["analyzed_tickets"], 0)
        with self.sessions() as session:
            self.assertIsNotNone(session.get(SlaClock, case["ticket_id"]).first_response_at)
            self.assertFalse(session.get(PortalCase, case["id"]).consultant_involved)

    def test_ai_start_mode_sends_portal_tickets_to_openai_within_the_budget(self):
        self.settings(live_enabled=True, portal_live_enabled=True, daily_budget_usd=1)
        self.assertTrue(self.portal()[1]["mock"])  # The browser asks for local rules and gets them.
        self.generate.assert_not_called()
        with patch.dict("os.environ", RESOLVEAI_AI="true"):
            self.assertTrue(self.request("GET", "/auth/me")[1]["ai"])
            key = str(uuid4())
            status, case = self.portal(key=key)
            self.assertEqual((status, case["mock"]), (201, False))
            self.assertEqual(self.portal(key=key)[1]["ticket_id"], case["ticket_id"])
            self.generate.assert_called_once()
            self.settings(live_enabled=True, portal_live_enabled=True, daily_budget_usd=0)
            self.assertEqual(self.portal()[1]["state"], "escalated")  # No budget: a person takes over.
            self.generate.assert_called_once()

    def test_ownership_idempotency_validation_and_risk_escalation(self):
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(lambda _: self.portal(key=key), range(5)))
        self.assertEqual({value[1]["ticket_id"] for value in results}, {results[0][1]["ticket_id"]})
        self.assertEqual(self.portal("Other", key)[0], 409)
        case = self.portal("Podejrzane MFA VPN")[1]
        self.assertEqual(case["state"], "escalated")
        self.assertIsNone(case["answer"])
        self.assertEqual(self.decision(case, "confirm")[0], 409)
        self.assertEqual(self.decision(case, "escalate")[0], 200)
        self.assertEqual(self.request("GET", f"/portal/api/cases/{case['id']}", headers={"Cookie":"resolveai_employee="+secrets.token_urlsafe(32)})[0],404)
        self.assertEqual(self.request("GET", "/portal/api/cases")[0], 401)
        self.assertEqual(self.portal(title=" ")[0], 422)
        self.assertEqual(self.portal(mock=False)[0], 403)
        self.generate.assert_not_called()
        with self.sessions() as session:
            self.assertEqual(len(session.scalars(select(Analysis)).all()), 2)

    def test_handoff_only_answer_cannot_be_confirmed_as_employee_resolution(self):
        case=self.portal()[1]
        with self.sessions() as session:
            row=session.get(Analysis,session.get(PortalCase,case['id']).analysis_id)
            row.result=dict(row.result,requires_human=False,confidence=.99,
                proposed_response='Przekażemy zgłoszenie do Digital Workplace. Konsultant zainstaluje aplikację.')
            session.commit()
        viewed=self.request('GET',f"/portal/api/cases/{case['id']}",headers=self.cookie)[1]
        self.assertEqual(viewed['state'],'handoff_required');self.assertIsNone(viewed['answer'])
        self.assertEqual(self.decision(case,'confirm')[0],409)

    def test_employee_cannot_use_operator_only_or_stale_knowledge(self):
        case = self.portal()[1]
        self.request("PUT", f"/desk/api/knowledge/{self.document['id']}", dict(title="VPN", content="Internal VPN secret procedure", active=True, employee_visible=False, version=2))
        self.assertEqual(self.decision(case, "confirm")[0], 409)
        viewed = self.request("GET", f"/portal/api/cases/{case['id']}", headers=self.cookie)[1]
        self.assertIsNone(viewed["answer"])
        self.assertEqual(viewed["sources"], [])
        self.assertEqual(self.portal()[1]["state"], "escalated")

    def test_conversation_reaches_both_sides_once_and_reopens_closed_case(self):
        self.settings(sla_enabled=True)
        case = self.portal("Podejrzane MFA VPN")[1]; ticket = case["ticket_id"]
        desk, mine = f"/desk/api/tickets/{ticket}", f"/portal/api/cases/{case['id']}"
        self.assertEqual(self.request("GET", desk)[1]["messages"], [])
        reply = dict(request_id=str(uuid4()), body="Zmień hasło. <b>Pilne</b>")
        revision = self.request("GET", desk)[1]["ticket"]["revision"]
        for _ in range(2): self.assertEqual(self.request("POST", desk + "/messages", reply)[0], 201)
        self.assertEqual(self.request("POST", desk + "/messages", dict(reply, body="Inna treść"))[0], 409)
        self.assertEqual(self.request("POST", desk + "/messages", dict(request_id=str(uuid4()), body="  "))[0], 422)
        after = self.request("GET", desk)[1]
        self.assertEqual((after["ticket"]["status"], after["ticket"]["revision"]), ("in_progress", revision + 1), "Replying takes the ticket once")
        row = after["analyses"][0]
        self.assertEqual(row["review"], "pending")
        self.assertEqual(self.request("POST", f"/desk/api/analyses/{row['id']}/review", dict(decision="reject", expected_revision=revision + 1))[0], 422)
        self.assertEqual(self.request("POST", f"/desk/api/analyses/{row['id']}/review", dict(decision="accept", expected_revision=revision + 1))[0], 200)
        self.assertIsNotNone(after["sla"]["first_response_at"])
        seen = self.request("GET", mine, headers=self.cookie)[1]["messages"]
        self.assertEqual([(item["author"], item["body"]) for item in seen], [("consultant", reply["body"])])
        self.assertNotIn("name", seen[0])
        answer = dict(request_id=str(uuid4()), body="Dziękuję, nadal nie działa")
        self.assertEqual(self.request("POST", mine + "/messages", answer, {"Cookie": "resolveai_employee=" + secrets.token_urlsafe(32)})[0], 404)
        self.assertEqual(self.request("POST", mine + "/messages", answer, self.cookie)[0], 201)
        self.assertEqual([item["id"] for item in self.request("GET", "/desk/api/tickets?awaiting=true")[1]["items"]], [ticket])
        self.assertEqual(self.request("PATCH", f"/tickets/{ticket}", {"status": "resolved"})[0], 200)
        self.assertEqual(self.request("GET", "/desk/api/tickets?awaiting=true")[1]["total"], 0)
        status, reopened = self.request("POST", mine + "/messages", dict(request_id=str(uuid4()), body="Problem wrócił"), self.cookie)
        self.assertEqual((status, reopened["state"], reopened["ticket_status"], len(reopened["messages"])), (201, "escalated", "in_progress", 3))
        self.assertEqual(self.request("GET", "/desk/api/tickets?sort=urgent")[1]["items"][0]["id"], ticket)
        self.assertIsNone(self.request("GET", f"/desk/api/tickets/{self.ticket['id']}")[1]["messages"])
        self.assertEqual(self.request("POST", f"/desk/api/tickets/{self.ticket['id']}/messages", dict(request_id=str(uuid4()), body="Test"))[0], 409)

    def test_portal_case_is_triaged_automatically_and_keeps_its_safety_rules(self):
        network = self.request("GET", "/desk/api/teams")[1]
        soc = self.request("POST", "/desk/api/teams", {"name": "Security Operations"})[1]
        self.settings(sla_enabled=True, auto_route=True)
        solved = self.portal()[1]
        self.assertEqual(solved["state"], "recommended")
        self.assertEqual(self.request("GET", f"/desk/api/tickets/{solved['ticket_id']}")[1]["ticket"]["category"], "network")
        self.assertEqual(self.decision(solved, "confirm")[1]["state"], "confirmed")
        risky = self.portal("Podejrzane MFA VPN")[1]
        self.assertEqual((risky["state"], risky["team"], risky["answer"]), ("escalated", soc["name"], None))
        detail = self.request("GET", f"/desk/api/tickets/{risky['ticket_id']}")[1]
        self.assertEqual((detail["ticket"]["priority"], detail["ticket"]["escalated"], detail["sla"]["policy"]["priority"]), ("high", True, "high"))
        self.assertEqual(detail["analyses"][0]["review"], "auto_applied")
        failed = self.portal()[1]
        self.assertEqual(self.decision(failed, "escalate")[1]["team"], network[0]["name"])

    def test_reply_can_close_the_case_but_never_over_an_unread_message(self):
        case = self.portal("Podejrzane MFA VPN")[1]
        desk, mine = f"/desk/api/tickets/{case['ticket_id']}", f"/portal/api/cases/{case['id']}"
        self.request("POST", mine + "/messages", dict(request_id=str(uuid4()), body="Jeszcze jedno"), self.cookie)
        final = dict(request_id=str(uuid4()), body="Konto zabezpieczone.", resolve=True, seen_messages=0)
        self.assertEqual(self.request("POST", desk + "/messages", final)[0], 409)
        self.assertEqual(self.request("GET", desk)[1]["ticket"]["status"], "new")
        for _ in range(2): self.assertEqual(self.request("POST", desk + "/messages", dict(final, seen_messages=1))[0], 201)
        seen = self.request("GET", mine, headers=self.cookie)[1]
        self.assertEqual((seen["state"], seen["ticket_status"], seen["messages"][-1]["body"], len(seen["messages"])), ("operator_resolved", "resolved", final["body"], 2))

    def test_confirmed_case_reopened_by_message_leaves_self_service_kpi(self):
        case = self.portal()[1]
        self.assertEqual(self.decision(case, "confirm")[1]["state"], "confirmed")
        self.assertEqual(self.request("GET", "/desk/api/analytics")[1]["self_service"]["mock"]["employee_confirmed"], 1)
        reopened = self.request("POST", f"/portal/api/cases/{case['id']}/messages", dict(request_id=str(uuid4()), body="Wróciło"), self.cookie)[1]
        self.assertEqual((reopened["state"], reopened["ticket_status"]), ("escalated", "in_progress"))
        self.assertEqual(self.request("GET", "/desk/api/analytics")[1]["self_service"]["mock"]["employee_confirmed"], 0)

    def test_unresolved_escalates_once_and_correction_wins(self):
        case = self.portal()[1]
        self.assertEqual(self.decision(case, "escalate")[0], 200)
        self.assertEqual(self.decision(case, "escalate")[0], 200)
        self.assertEqual(self.decision(case, "confirm")[0], 409)
        other = self.portal()[1]
        self.request("PATCH", f"/tickets/{other['ticket_id']}", {"title":"Manual correction"})
        self.assertEqual(self.decision(other, "confirm")[0], 409)
        with self.sessions() as session:
            self.assertEqual(len(session.scalars(select(AuditEvent).where(AuditEvent.ticket_id==case['ticket_id'],AuditEvent.action=='portal.escalated')).all()),1)

    def test_sla_snapshots_monitoring_idempotent_escalation_and_off_switch(self):
        config = self.request("GET", "/desk/api/sla")[1]
        payload = dict(revision=config["revision"], enabled=True, policies=config["policies"])
        self.assertEqual(self.request("PUT", "/desk/api/sla", payload)[0], 200)
        ticket = self.request("POST", "/tickets", {"title":"SLA test", "description":"Details"})[1]
        with self.sessions() as session:
            clock = session.get(SlaClock, ticket["id"])
            self.assertEqual(clock.policy_snapshot["response_minutes"],60)
            clock.response_due = now()-timedelta(minutes=1)
            clock.resolution_due = now()-timedelta(seconds=30)
            session.commit()
        self.assertEqual(self.request("POST", "/desk/api/sla/sweep")[1]["processed"],1)
        self.assertEqual(self.request("POST", "/desk/api/sla/sweep")[1]["processed"],0)
        detail = self.request("GET", f"/desk/api/tickets/{ticket['id']}")[1]
        self.assertTrue(detail["sla"]["resolution_breached"])
        self.assertTrue(detail["ticket"]["escalated"])
        self.assertEqual(sum(event["action"]=="sla.breached" for event in detail["audit"]),2)
        self.settings(sla_enabled=False)
        later = self.request("POST", "/tickets", {"title":"No SLA", "description":"Details"})[1]
        self.assertIsNone(self.request("GET",f"/desk/api/tickets/{later['id']}")[1]["sla"])
        payload["policies"][0]["resolution_minutes"]=0
        self.assertEqual(self.request("PUT","/desk/api/sla",payload)[0],422)

    def test_response_recording_and_policy_change_do_not_reset_deadlines(self):
        self.settings(sla_enabled=True)
        ticket=self.request("POST","/tickets",dict(title="Response",description="Details"))[1]
        detail=self.request("GET",f"/desk/api/tickets/{ticket['id']}")[1]
        from app.services.sla import record_response
        from app.models import TicketRecord
        with self.sessions() as session:
            record_response(session,session.get(TicketRecord,ticket['id'])); session.commit()
        self.settings(sla_enabled=True)
        after=self.request("GET",f"/desk/api/tickets/{ticket['id']}")[1]
        self.assertEqual(detail['sla']['resolution_due'],after['sla']['resolution_due'])
        self.assertIsNotNone(after['sla']['first_response_at'])

    def test_analytics_keeps_mock_and_live_cohorts_and_sla_denominators_separate(self):
        self.settings(sla_enabled=True,baseline_minutes=20,hourly_cost_usd=30)
        case=self.portal()[1]
        self.decision(case,'confirm')
        data=self.request('GET','/desk/api/analytics')[1]
        self.assertEqual(data['self_service']['mock']['confirmed_without_consultant'],1)
        self.assertEqual(data['self_service']['live']['employee_confirmed'],0)
        self.assertEqual(data['self_service']['mock']['scenario_gross_savings_usd'],10)
        self.assertEqual(data['sla']['resolution_met'],1)
        self.assertEqual(data['automation']['fully_autonomous_resolutions'],0)
        self.request('PATCH',f"/tickets/{case['ticket_id']}",dict(status='new'))
        data=self.request('GET','/desk/api/analytics')[1]
        self.assertEqual(data['self_service']['mock']['confirmed_without_consultant'],0)

    def test_employee_escalation_during_generation_wins_and_is_not_duplicated(self):
        from app.services.mock_triage import recommend
        key=str(uuid4())
        def delayed(*args):
            case=self.request('GET',f'/portal/api/cases/{key}',headers=self.cookie)[1]
            self.assertEqual(self.decision(case,'escalate')[0],200)
            return recommend(*args)
        with patch('app.services.desk_analysis.mock_recommendation',side_effect=delayed):
            case=self.portal(key=key)[1]
        self.assertEqual(case['state'],'escalated')
        with self.sessions() as session:
            self.assertEqual(len(session.scalars(select(AuditEvent).where(AuditEvent.ticket_id==case['ticket_id'],AuditEvent.action=='portal.escalated')).all()),1)

    def test_interrupted_portal_recovery_reuses_result_or_escalates_without_sdk(self):
        from app.portal import recover
        ready=self.portal()[1]
        with self.sessions() as session:
            case=session.get(PortalCase,ready['id']);case.state='open';case.created_at=now()-timedelta(minutes=3)
            missing=PortalCase(id=str(uuid4()),owner_hash='f'*64,fingerprint='f'*64,ticket_id=self.ticket['id'],analysis_id=str(uuid4()),
                state='open',mock=True,consultant_involved=False,created_at=now()-timedelta(minutes=3))
            session.add(missing);session.commit();missing_id=missing.id
            recover(session)
            self.assertEqual(session.get(PortalCase,ready['id'],populate_existing=True).state,'recommended')
            self.assertEqual(session.get(PortalCase,missing_id,populate_existing=True).state,'escalated')
            recover(session)
        self.generate.assert_not_called()

    def test_database_failure_is_safe_and_health_contract_remains_available(self):
        from app.main import app
        from app.database import get_session
        from sqlalchemy.exc import OperationalError
        previous=app.dependency_overrides[get_session]
        def unavailable(): raise OperationalError('private SQL',{},RuntimeError('private-credential'))
        app.dependency_overrides[get_session]=unavailable
        try:
            status,body=self.request('GET','/tickets')
            self.assertEqual(status,503)
            self.assertNotIn('private',json.dumps(body))
            self.assertEqual(self.request('GET','/health'),(200,{'status':'ok'}))
        finally: app.dependency_overrides[get_session]=previous
