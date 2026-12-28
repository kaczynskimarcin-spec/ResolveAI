"""Durable n8n protocol, multi-label routing and at-most-once API billing. SDK mocked."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
import json
import os
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from sqlalchemy import func, select

from app.desk_models import Analysis, AutomationJob, AuditEvent
from app.services.desk_support import now
from app.services.openai_service import OpenAIServiceTimeoutError
import test_desk as desk_fixture


class AutomationTests(unittest.TestCase):
    setUpClass = classmethod(desk_fixture.DeskTests.setUpClass.__func__)
    stop = classmethod(desk_fixture.DeskTests.stop.__func__)
    settings = desk_fixture.DeskTests.settings

    @classmethod
    def request(cls, method, path, body=None, headers=None):
        headers = headers if headers is not None else ({"X-ResolveAI-Token": cls.token} if hasattr(cls, "token") else {})
        data = json.dumps(body).encode() if body is not None else None
        request = Request(cls.url + path, data=data, method=method, headers=headers)
        if data is not None: request.add_header("Content-Type", "application/json")
        try: response = build_opener(ProxyHandler({})).open(request, timeout=30)
        except HTTPError as error: response = error
        with response:
            data = response.read()
            return response.status, json.loads(data) if data else None

    def setUp(self):
        desk_fixture.DeskTests.setUp(self)
        type(self).token = "test-capability-" + uuid4().hex
        patch.dict(os.environ, {"AUTOMATION_TOKEN": self.token}).start()
        self.workplace = self.request("POST", "/desk/api/teams", {"name": "Digital Workplace"})[1]
        self.iam = self.request("POST", "/desk/api/teams", {"name": "Identity & Access Management"})[1]
        self.soc = self.request("POST", "/desk/api/teams", {"name": "Security Operations"})[1]
        self.l1 = self.request("POST", "/desk/api/teams", {"name": "Service Desk L1"})[1]

    def create(self, title="VPN i monitor laptopa", **options):
        return self.request("POST", "/tickets", {"title": title, "description": "VPN timeout, monitor stacji dokującej nie działa."}, **options)

    def claim(self):
        return self.request("POST", "/desk/api/automation/jobs/claim")[1]

    def analyze(self, job):
        return self.request("POST", f"/desk/api/automation/jobs/{job['id']}/analyze", {"lease_token": job["lease_token"]})

    def finish(self, job, decision):
        return self.request("POST", f"/desk/api/automation/jobs/{job['id']}/finish", {"lease_token": job["lease_token"], "decision": decision})

    def detail(self, ticket):
        return self.request("GET", f"/desk/api/tickets/{ticket['id']}")[1]

    def test_multi_category_primary_supporting_and_legacy_aliases(self):
        payload = dict(expected_revision=1, categories=["network", "hardware"], primary_team_id=self.team["id"],
            supporting_team_ids=[self.workplace["id"]], priority="high", status="in_progress", escalated=False, note="Ręczna korekta")
        status, result = self.request("PATCH", f"/desk/api/tickets/{self.ticket['id']}/work", payload)
        self.assertEqual(status, 200)
        self.assertEqual(result["categories"], ["network", "hardware"])
        self.assertEqual((result["category"], result["team_id"], result["primary_team_id"]), ("network", self.team["id"], self.team["id"]))
        self.assertEqual(result["supporting_team_ids"], [self.workplace["id"]])
        for changes in (dict(categories=["network", "network"]), dict(supporting_team_ids=[self.team["id"]]),
                        dict(supporting_team_ids=[99999]), dict(team_id=self.soc["id"]), dict(category="security")):
            self.assertEqual(self.request("PATCH", f"/desk/api/tickets/{self.ticket['id']}/work", dict(payload, expected_revision=2, **changes))[0], 422)

    def test_http_claim_analyze_route_once_and_mock_excluded_from_real_ai_kpis(self):
        self.settings(automation_enabled=True, automation_mock=True, auto_route=True)
        _, ticket = self.create()
        job = self.claim()[0]
        status, result = self.analyze(job)
        self.assertEqual((status, result["disposition"]), (200, "route"))
        self.assertEqual(self.finish(job, "route")[0], 200)
        self.assertEqual(self.finish(job, "route")[1]["disposition"], "finished")
        self.assertEqual(self.analyze(job)[1]["disposition"], "finished")
        detail = self.detail(ticket)
        self.assertEqual(detail["ticket"]["categories"], ["network", "hardware"])
        self.assertEqual(detail["ticket"]["primary_team_id"], self.team["id"])
        self.assertEqual(detail["ticket"]["supporting_team_ids"], [self.workplace["id"]])
        self.assertEqual(len(detail["analyses"]), 1)
        self.assertEqual(detail["analyses"][0]["review"], "auto_applied")
        self.assertEqual(sum(event["action"] == "automation.routed" for event in detail["audit"]), 1)
        kpi = self.request("GET", "/desk/api/overview")[1]
        self.assertEqual((kpi["analyzed_tickets"], kpi["ai_cost_usd"]), (0, 0))
        self.generate.assert_not_called()

    def test_security_reaches_responsible_team_at_once_but_stays_with_a_human(self):
        self.settings(automation_enabled=True, auto_route=True, sla_enabled=True)
        _, ticket = self.create("VPN MFA podejrzane logowanie")
        before = self.detail(ticket)["sla"]
        job = self.claim()[0]
        self.assertEqual(self.analyze(job)[1]["disposition"], "escalate")
        self.assertEqual(self.finish(job, "route")[0], 409)
        self.assertEqual(self.finish(job, "escalate")[0], 200)
        detail = self.detail(ticket)
        self.assertTrue(detail["ticket"]["escalated"])
        self.assertEqual((detail["ticket"]["primary_team_id"], detail["ticket"]["priority"], detail["ticket"]["status"]), (self.soc["id"], "high", "new"))
        self.assertEqual(detail["analyses"][0]["review"], "auto_applied")
        self.assertLess(detail["sla"]["response_due"], before["response_due"])
        self.assertEqual(detail["sla"]["policy"]["priority"], "high")

    def test_without_auto_routing_a_human_still_accepts_the_recommendation(self):
        self.settings(automation_enabled=True, auto_route=False)
        _, ticket = self.create("VPN MFA podejrzane logowanie")
        job = self.claim()[0]; self.analyze(job)
        self.assertEqual(self.finish(job, "escalate")[0], 200)
        detail = self.detail(ticket)
        self.assertEqual(detail["ticket"]["primary_team_id"], self.l1["id"])
        row = detail["analyses"][0]
        self.assertIn("security", row["result"]["categories"])
        self.assertEqual(self.request("POST", f"/desk/api/analyses/{row['id']}/review", dict(decision="accept", expected_revision=detail["ticket"]["revision"], note="Zweryfikowano"))[0], 200)
        self.assertEqual(self.detail(ticket)["ticket"]["primary_team_id"], self.soc["id"])

    def test_ticket_idempotency_parallel_and_deleted_tombstone(self):
        self.settings(automation_enabled=True)
        key = str(uuid4()); barrier = threading.Barrier(8)
        def send(_):
            barrier.wait(timeout=10)
            return self.create(headers={"Idempotency-Key": key})
        with ThreadPoolExecutor(max_workers=8) as executor: results = list(executor.map(send, range(8)))
        self.assertTrue(all(status == 201 for status, _ in results))
        ids = {row["id"] for _, row in results}; self.assertEqual(len(ids), 1)
        ticket = results[0][1]
        self.assertEqual(len(self.detail(ticket)["automation"]), 1)
        self.assertEqual(self.create("Different title", headers={"Idempotency-Key": key})[0], 409)
        self.assertEqual(self.request("DELETE", f"/tickets/{ticket['id']}")[0], 204)
        self.assertEqual(self.create(headers={"Idempotency-Key": key})[0], 410)

    def test_claim_parallel_has_one_owner_and_auth_does_not_expose_ui(self):
        self.settings(automation_enabled=True)
        self.create()
        with ThreadPoolExecutor(max_workers=8) as executor: batches = list(executor.map(lambda _: self.claim(), range(8)))
        self.assertEqual(sum(len(batch) for batch in batches), 1)
        self.assertEqual(self.request("POST", "/desk/api/automation/jobs/claim", headers={})[0], 401)
        self.assertEqual(self.request("POST", "/desk/api/automation/jobs/claim", headers={"Host": "host.docker.internal", "X-ResolveAI-Token": self.token})[0], 200)
        self.assertEqual(self.request("GET", "/health", headers={"Host": "host.docker.internal", "X-ResolveAI-Token": self.token})[0], 403)

    def test_lost_worker_before_analysis_never_calls_api_and_escalates(self):
        self.settings(automation_enabled=True, auto_route=True)
        _, ticket = self.create(); job = self.claim()[0]
        with self.sessions() as session:
            row = session.get(AutomationJob, job["id"])
            row.status = "analyzing"; row.lease_until = now() - timedelta(seconds=1); session.commit()
        reclaimed = self.claim()[0]
        self.assertNotEqual(job["lease_token"], reclaimed["lease_token"])
        self.assertEqual(self.analyze(job)[0], 409)
        self.assertEqual(self.analyze(reclaimed)[1]["disposition"], "escalate")
        self.finish(reclaimed, "escalate")
        self.assertTrue(self.detail(ticket)["ticket"]["escalated"])
        self.assertEqual(self.detail(ticket)["analyses"], [])
        self.generate.assert_not_called()

    def test_failed_live_call_recovery_never_retries_sdk_and_preserves_reservation(self):
        self.settings(automation_enabled=True, automation_mock=False, live_enabled=True, auto_route=True)
        self.generate.side_effect = OpenAIServiceTimeoutError("private timeout")
        _, ticket = self.create(); job = self.claim()[0]
        self.assertEqual(self.analyze(job)[1]["disposition"], "escalate")
        with self.sessions() as session:
            row = session.get(AutomationJob, job["id"]); row.lease_until = now() - timedelta(seconds=1); session.commit()
        reclaimed = self.claim()[0]
        self.assertEqual(self.analyze(reclaimed)[1]["disposition"], "escalate")
        self.finish(reclaimed, "escalate")
        self.generate.assert_called_once()
        self.assertGreater(self.request("GET", "/desk/api/overview")[1]["daily_committed_usd"], 0)
        self.assertEqual(len(self.detail(ticket)["analyses"]), 1)

    def test_manual_edit_during_ai_wins_and_cost_is_not_lost(self):
        self.settings(automation_enabled=True, automation_mock=False, live_enabled=True, auto_route=True)
        _, ticket = self.create()
        def generate(*args, **kwargs):
            self.request("PATCH", f"/tickets/{ticket['id']}", {"priority": "low"})
            return self.generation
        self.generate.side_effect = generate
        job = self.claim()[0]; self.analyze(job)
        self.finish(job, "escalate")
        detail = self.detail(ticket)
        self.assertEqual(detail["ticket"]["priority"], "low")
        self.assertEqual(detail["automation"][0]["status"], "cancelled")
        self.assertGreater(detail["analyses"][0]["cost_usd"], 0)

    def test_completed_paid_analysis_reused_after_lease_loss_and_new_schema(self):
        self.settings(automation_enabled=True, automation_mock=False, live_enabled=True, auto_route=True)
        result = dict(self.recommendation)
        result.pop("category"); result.pop("team_id")
        result.update(categories=["network", "hardware"], primary_team_id=self.team["id"], supporting_team_ids=[self.workplace["id"]])
        self.generate.return_value = replace(self.generation, text=json.dumps(result))
        _, ticket = self.create(); job = self.claim()[0]
        self.assertEqual(self.analyze(job)[1]["disposition"], "route")
        schema = self.generate.call_args.kwargs["response_schema"]
        self.assertNotIn("category", schema["properties"])
        self.assertNotIn("team_id", schema["properties"])
        self.assertEqual(set(schema["required"]), set(schema["properties"]))
        self.assertIn(self.workplace["id"], schema["properties"]["supporting_team_ids"]["items"]["enum"])
        with self.sessions() as session:
            row = session.get(AutomationJob, job["id"])
            row.status = "analyzing"; row.lease_until = now() - timedelta(seconds=1); session.commit()
        reclaimed = self.claim()[0]
        self.assertEqual(self.analyze(reclaimed)[1]["disposition"], "route")
        self.assertEqual(self.finish(job, "route")[0], 409)
        self.assertEqual(self.finish(reclaimed, "route")[0], 200)
        self.generate.assert_called_once()
        detail = self.detail(ticket)
        self.assertEqual(len(detail["analyses"]), 1)
        self.assertEqual(detail["ticket"]["supporting_team_ids"], [self.workplace["id"]])
        self.assertGreater(detail["analyses"][0]["cost_usd"], 0)

    def test_supporting_team_archived_before_finish_blocks_routing(self):
        self.settings(automation_enabled=True, auto_route=True)
        _, ticket = self.create(); job = self.claim()[0]
        self.assertEqual(self.analyze(job)[1]["disposition"], "route")
        self.assertEqual(self.request("PUT", f"/desk/api/teams/{self.workplace['id']}",
            dict(name=self.workplace["name"], description="Archived", active=False))[0], 200)
        self.assertEqual(self.finish(job, "route")[0], 409)
        self.assertEqual(self.finish(job, "escalate")[0], 200)
        detail = self.detail(ticket)
        self.assertTrue(detail["ticket"]["escalated"])
        self.assertEqual(detail["ticket"]["supporting_team_ids"], [])
        self.assertEqual(detail["ticket"]["categories"], ["other"])
        self.generate.assert_not_called()

    def test_off_switch_no_backfill_no_extra_manual_call_and_budget_blocks(self):
        self.create(); self.assertEqual(self.claim(), [])
        self.settings(automation_enabled=True)
        self.assertEqual(self.claim(), [])
        _, ticket = self.create()
        self.assertEqual(self.request("POST", f"/desk/api/tickets/{ticket['id']}/analyses", dict(request_id=str(uuid4()), expected_revision=1, mock=True))[0], 409)
        self.settings(automation_enabled=False)
        self.assertEqual(self.claim(), [])
        self.generate.assert_not_called()
        self.settings(automation_enabled=True, automation_mock=False, live_enabled=True, daily_budget_usd=0)
        # Already queued mock keeps its free mode, newer paid request is rejected before the SDK.
        job = self.claim()[0]; self.analyze(job); self.finish(job, "escalate")
        _, paid = self.create(); job = self.claim()[0]
        self.assertEqual(self.analyze(job)[1]["disposition"], "escalate")
        self.finish(job, "escalate")
        self.generate.assert_not_called()


if __name__ == "__main__": unittest.main()
