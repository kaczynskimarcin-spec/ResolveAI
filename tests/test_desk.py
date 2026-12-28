"""PostgreSQL + HTTP integration, SDK mocks only. Never bills OpenAI."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import uvicorn

from app.config import get_database_url
from app.desk_schemas import SettingsInput
from app.services.openai_service import GenerationResult, OpenAIServiceTimeoutError

ROOT = Path(__file__).resolve().parents[1]


class DeskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Not .start(): patch.stopall in per-test cleanup would also undo it after the first test.
        cls.enterClassContext(patch.dict(os.environ,{'RESOLVEAI_ENV':'test','AUTH_COOKIE_SECURE':'false'}))
        url = get_database_url()
        cls.admin = psycopg.connect(host=url.host, port=url.port or 5432, dbname="postgres", user="n8n", password=os.environ["POSTGRES_PASSWORD"], autocommit=True)
        cls.addClassCleanup(cls.admin.close)
        cls.test_name = "resolveai_desk_test_" + uuid4().hex
        cls.admin.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(cls.test_name), sql.Identifier(url.username)))
        cls.addClassCleanup(lambda: cls.admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(cls.test_name))))
        cls.test_url = url.set(database=cls.test_name)
        cls.environment = dict(os.environ, DATABASE_URL=cls.test_url.render_as_string(hide_password=False))
        migrated = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=cls.environment, capture_output=True, timeout=60)
        if migrated.returncode:
            raise RuntimeError(migrated.stderr.decode())
        cls.engine = create_engine(cls.test_url, pool_pre_ping=True)
        cls.addClassCleanup(cls.engine.dispose)
        cls.sessions = sessionmaker(bind=cls.engine, expire_on_commit=False)
        from app.main import app
        from app.database import get_session
        def dependency():
            with cls.sessions() as session:
                yield session
        app.dependency_overrides[get_session] = dependency
        cls.addClassCleanup(lambda: app.dependency_overrides.pop(get_session, None))
        cls.socket = socket.socket(); cls.socket.bind(("127.0.0.1", 0))
        cls.url = f"http://127.0.0.1:{cls.socket.getsockname()[1]}"
        cls.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
        cls.thread = threading.Thread(target=cls.server.run, kwargs={"sockets": [cls.socket]}, daemon=True)
        cls.thread.start(); cls.addClassCleanup(cls.stop)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if cls.request("GET", "/health")[0] == 200: return
            except (URLError, ConnectionError, TimeoutError): time.sleep(.05)
        raise RuntimeError("Desk server did not start")

    @classmethod
    def stop(cls):
        cls.server.should_exit = True; cls.thread.join(timeout=10); cls.socket.close()

    @classmethod
    def request(cls, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(cls.url + path, data=data, method=method, headers=headers or {})
        if data is not None: request.add_header("Content-Type", "application/json")
        try: response = build_opener(ProxyHandler({})).open(request, timeout=30)
        except HTTPError as error: response = error
        with response:
            content = response.read()
            return response.code, json.loads(content) if content and "application/json" in response.headers.get("Content-Type", "") else content

    def setUp(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("TRUNCATE desk_settings, desk_teams, desk_knowledge, desk_analyses, desk_audit, tickets RESTART IDENTITY CASCADE")
        self.addCleanup(patch.stopall)
        self.generate = patch("app.services.desk_analysis.generate_response").start()
        patch.dict(os.environ, {"OPENAI_MODEL": "gpt-6-luna"}).start()
        _, self.ticket = self.request("POST", "/tickets", {"title": "VPN połączenie", "description": "VPN błąd połączenia"})
        _, self.team = self.request("POST", "/desk/api/teams", {"name": "Sieć", "description": "VPN, sieć i łączność"})
        _, self.document = self.request("POST", "/desk/api/knowledge", {"title": "VPN", "content": "VPN: zweryfikuj komunikat błędu i skontaktuj się z zespołem sieci."})
        _, sources = self.request("GET", "/desk/api/search?q=VPN")
        self.chunk = sources[0]["chunk_id"]
        self.recommendation = dict(category="network", priority="high", team_id=self.team["id"], summary="Problem VPN", proposed_response="Podaj komunikat błędu VPN.", confidence=.97, requires_human=False, reason="Dopasowano procedurę VPN.", citations=[self.chunk])
        self.generation = GenerationResult(json.dumps(self.recommendation), "gpt-6-luna", 250, 100, 100, 200, 0, "completed", service_tier="default")
        self.generate.return_value = self.generation

    def settings(self, **changes):
        _, settings = self.request("GET", "/desk/api/settings")
        settings.update(changes)
        status, result = self.request("PUT", "/desk/api/settings", settings)
        self.assertEqual(status, 200)
        return result

    def analyze(self, mock=True, key=None, revision=None):
        if revision is None: revision = self.request("GET", f"/desk/api/tickets/{self.ticket['id']}")[1]["ticket"]["revision"]
        return self.request("POST", f"/desk/api/tickets/{self.ticket['id']}/analyses", {"request_id": key or str(uuid4()), "expected_revision": revision, "mock": mock})

    def review(self, analysis, decision="accept", revision=None):
        if revision is None: revision = self.request("GET", f"/desk/api/tickets/{self.ticket['id']}")[1]["ticket"]["revision"]
        return self.request("POST", f"/desk/api/analyses/{analysis['id']}/review", {"decision": decision, "expected_revision": revision, "note": "Zweryfikowano ręcznie"})

    def test_dashboard_mock_is_free_idempotent_and_preserves_contract(self):
        for path in ("/desk", "/desk/assets/desk.js", "/desk/assets/desk.css"):
            self.assertEqual(self.request("GET", path)[0], 200)
        key = str(uuid4()); status, analysis = self.analyze(key=key)
        self.assertEqual((status, analysis["status"], analysis["cost_usd"]), (200, "completed", 0))
        self.assertEqual(self.analyze(key=key)[1]["id"], key)
        self.generate.assert_not_called()
        self.assertEqual(self.request("GET", "/tickets")[1], [self.ticket])
        self.assertEqual(self.review(analysis)[1]["review"], "accepted")
        self.assertEqual(self.request("GET", "/tickets")[1][0]["priority"], "medium")
        self.assertEqual(self.request("GET", "/desk/api/overview")[1]["analyzed_tickets"], 0)
        self.assertEqual(self.review(analysis)[0], 409)

    def test_queue_search_filters_and_urgency_order(self):
        def queue(query): return [item["id"] for item in self.request("GET", "/desk/api/tickets?" + query)[1]["items"]]
        first = self.ticket["id"]
        def add(title, description, **extra): return self.request("POST", "/tickets", dict(title=title, description=description, **extra))[1]["id"]
        self.settings(sla_enabled=True)
        low = add("Klawiatura", f"Zepsuty klawisz {first}", priority="low")
        high = add("Awaria", "Monitor nie działa", priority="high")
        done = add("Stare", "Zamknięte", priority="high", status="resolved")
        self.assertEqual(queue("q=monitor"), [high])
        self.assertEqual(queue(f"q=%23{first}"), [first])
        self.assertEqual(queue(f"q={first}"), [low, first])
        self.assertEqual(queue(""), [done, high, low, first])
        self.assertEqual(queue("status=open&sort=oldest"), [first, low, high])
        self.assertEqual(queue("sort=urgent"), [high, first, low, done])
        self.assertEqual(self.request("GET", "/desk/api/overview")[1]["unassigned"], 3)
        body = dict(expected_revision=1, category="hardware", team_id=self.team["id"], priority="low", status="new", escalated=False, note="Przydział")
        self.assertEqual(self.request("PATCH", f"/desk/api/tickets/{low}/work", body)[0], 200)
        self.assertEqual(queue(f"team_id={self.team['id']}"), [low])
        self.assertEqual(queue("status=open&unassigned=true"), [high, first])
        self.assertEqual(queue("overdue=true"), [])
        with self.engine.begin() as connection:
            connection.exec_driver_sql("UPDATE sla_clocks SET response_due = now() - interval '1 minute' WHERE ticket_id = %s", (low,))
        self.assertEqual(queue("overdue=true"), [low])
        self.assertEqual(queue("sort=urgent")[0], low, "Missed deadline outranks priority")
        self.assertEqual(self.request("GET", "/desk/api/tickets?sort=unknown")[0], 422)

    def test_live_disabled_and_limits_block_before_sdk(self):
        self.assertEqual(self.analyze(mock=False)[0], 403)
        self.settings(live_enabled=True, daily_budget_usd=0)
        self.assertEqual(self.analyze(mock=False)[0], 429)
        self.settings(daily_budget_usd=1, request_cap_usd=0)
        self.assertEqual(self.analyze(mock=False)[0], 429)
        self.settings(request_cap_usd=.03)
        with patch.dict(os.environ, {"OPENAI_MODEL": "unknown-model"}):
            self.assertEqual(self.analyze(mock=False)[0], 409)
        self.generate.assert_not_called()

    def test_live_classification_rag_review_and_cost(self):
        self.settings(live_enabled=True)
        status, analysis = self.analyze(mock=False)
        self.assertEqual((status, analysis["review"], analysis["status"]), (200, "pending", "completed"))
        call = self.generate.call_args
        self.assertIn("untrusted DATA", call.kwargs["instructions"])
        self.assertIn("VPN", call.args[0]); self.assertTrue(call.kwargs["response_schema"]["additionalProperties"] is False)
        self.assertAlmostEqual(analysis["cost_usd"], .00006)
        self.assertEqual(self.request("GET", "/tickets")[1][0]["priority"], "medium")
        self.assertEqual(self.review(analysis)[1]["review"], "accepted")
        _, detail = self.request("GET", f"/desk/api/tickets/{self.ticket['id']}")
        self.assertEqual((detail["ticket"]["team_id"], detail["ticket"]["category"], detail["ticket"]["priority"], detail["ticket"]["status"]), (self.team["id"], "network", "high", "new"))
        self.assertIn("analysis.accepted", [item["action"] for item in detail["audit"]])

    def test_auto_route_only_supported_safe_live_decisions(self):
        self.settings(live_enabled=True, auto_route=True)
        _, analysis = self.analyze(mock=False)
        self.assertEqual(analysis["review"], "auto_applied")
        overview = self.request("GET", "/desk/api/overview")[1]
        self.assertEqual((overview["auto_triaged_tickets"], overview["automation_percent"], overview["fully_automated_resolutions"]), (1, 100, 0))

    def test_missing_evidence_security_access_and_uncertainty_escalate(self):
        self.settings(live_enabled=True, auto_route=True)
        for changes in ({"confidence": .2}, {"citations": []}, {"category": "security"}, {"category": "access"}, {"requires_human": True}):
            with self.subTest(changes=changes):
                self.generate.return_value = replace(self.generation, text=json.dumps(dict(self.recommendation, **changes)))
                revision = self.request("GET", f"/desk/api/tickets/{self.ticket['id']}")[1]["ticket"]["revision"]
                key = str(uuid4())
                calls_before = self.generate.call_count
                _, analysis = self.analyze(mock=False, key=key, revision=revision)
                self.assertEqual(analysis["review"], "pending")
                self.assertEqual(self.analyze(mock=False, key=key, revision=revision)[0], 200)
                self.assertEqual(self.generate.call_count, calls_before + 1)
                detail = self.request("GET", f"/desk/api/tickets/{self.ticket['id']}")[1]
                self.assertTrue(detail["ticket"]["escalated"])
                self.assertEqual(self.review(analysis)[0], 200)

    def test_manual_changes_or_knowledge_or_prompt_make_analysis_stale(self):
        self.settings(live_enabled=True)
        _, analysis = self.analyze(mock=False)
        self.request("PATCH", f"/tickets/{self.ticket['id']}", {"description": "Nowe fakty"})
        self.assertEqual(self.review(analysis)[0], 409)
        _, analysis = self.analyze(mock=False)
        self.settings(system_prompt="Nowe instrukcje")
        self.assertEqual(self.review(analysis)[0], 409)
        _, analysis = self.analyze(mock=False)
        self.request("PUT", f"/desk/api/teams/{self.team['id']}", {"name": "Sieć", "description": "Nowy zakres odpowiedzialności", "active": True})
        self.assertEqual(self.review(analysis)[0], 409)
        _, analysis = self.analyze(mock=False)
        self.request("PUT", f"/desk/api/knowledge/{self.document['id']}", {"title": "VPN", "content": "Zmieniona procedura VPN", "active": False, "version": 1})
        self.assertEqual(self.review(analysis)[0], 409)
        self.assertEqual(self.request("GET", "/desk/api/search?q=VPN")[1], [])

    def test_invalid_ai_and_incomplete_output_never_changes_ticket(self):
        self.settings(live_enabled=True, auto_route=True)
        for generated in (replace(self.generation, text="not json"), replace(self.generation, text=json.dumps(dict(self.recommendation, team_id=999))), replace(self.generation, text=json.dumps(dict(self.recommendation, citations=[999]))), replace(self.generation, status="incomplete")):
            self.generate.return_value = generated
            _, analysis = self.analyze(mock=False)
            self.assertEqual(analysis["status"], "failed")
            self.assertEqual(analysis["cost_usd"], .00006)
        self.assertEqual(self.request("GET", "/tickets")[1], [self.ticket])

    def test_timeout_keeps_reservation_after_ticket_delete(self):
        self.settings(live_enabled=True)
        self.generate.side_effect = OpenAIServiceTimeoutError("private request detail")
        _, analysis = self.analyze(mock=False)
        self.assertEqual(analysis["status"], "failed"); self.assertIsNone(analysis["cost_usd"])
        self.assertNotIn("private", json.dumps(analysis)); self.assertGreater(analysis["reserved_usd"], 0)
        self.assertEqual(self.request("DELETE", f"/tickets/{self.ticket['id']}")[0], 204)
        overview = self.request("GET", "/desk/api/overview")[1]
        self.assertGreater(overview["daily_committed_usd"], 0)
        self.assertEqual(overview["uncertain_cost_requests"], 1)
        self.assertIsNone(self.request("GET", "/desk/api/analyses")[1]["items"][0]["ticket_id"])

    def test_duplicate_concurrent_live_requests_call_once(self):
        self.settings(live_enabled=True)
        key = str(uuid4()); barrier = threading.Barrier(8)
        def generate(*args, **kwargs): time.sleep(.2); return self.generation
        self.generate.side_effect = generate
        def send(_): barrier.wait(timeout=10); return self.analyze(mock=False, key=key, revision=1)
        with ThreadPoolExecutor(max_workers=8) as executor: responses = list(executor.map(send, range(8)))
        self.assertTrue(all(status == 200 for status, _ in responses)); self.generate.assert_called_once()
        self.assertEqual(self.request("GET", "/desk/api/analyses")[1]["total"], 1)

    def test_concurrent_budget_reservation_blocks_overspend(self):
        self.settings(live_enabled=True, daily_budget_usd=.003, request_cap_usd=.01)
        self.generate.side_effect = OpenAIServiceTimeoutError("timeout")
        barrier = threading.Barrier(8)
        def send(_): barrier.wait(timeout=10); return self.analyze(mock=False, revision=1)
        with ThreadPoolExecutor(max_workers=8) as executor: responses = list(executor.map(send, range(8)))
        self.assertIn(429, [status for status, _ in responses])
        overview = self.request("GET", "/desk/api/overview")[1]
        self.assertLessEqual(overview["daily_committed_usd"], .003)

    def test_change_during_generation_is_stale_and_cost_is_preserved(self):
        self.settings(live_enabled=True, auto_route=True)
        def generate(*args, **kwargs):
            self.request("PATCH", f"/tickets/{self.ticket['id']}", {"title": "Zmienione"})
            return self.generation
        self.generate.side_effect = generate
        _, analysis = self.analyze(mock=False)
        self.assertEqual((analysis["status"], analysis["review"]), ("completed", "stale"))
        self.assertGreater(analysis["cost_usd"], 0)

    def test_handling_kpis_and_optimistic_manual_work(self):
        self.settings(baseline_minutes=20, hourly_cost_usd=30)
        payload = dict(expected_revision=1, category="network", team_id=self.team["id"], priority="high", status="resolved", escalated=False, add_handling_minutes=5, note="Rozwiązano")
        self.assertEqual(self.request("PATCH", f"/desk/api/tickets/{self.ticket['id']}/work", payload)[0], 200)
        self.assertEqual(self.request("PATCH", f"/desk/api/tickets/{self.ticket['id']}/work", payload)[0], 409)
        kpi = self.request("GET", "/desk/api/overview")[1]
        self.assertEqual((kpi["average_handling_minutes"], kpi["estimated_saved_minutes"], kpi["estimated_gross_savings_usd"]), (5, 15, 7.5))
        self.assertGreaterEqual(kpi["average_resolution_minutes"], 0)

    def test_recommendation_survives_taking_the_ticket_and_expires_after_a_manual_correction(self):
        self.settings(sla_enabled=True)
        def prepared(title):
            ticket = self.request("POST", "/tickets", {"title": title, "description": "VPN błąd połączenia"})[1]
            row = self.request("POST", f"/desk/api/tickets/{ticket['id']}/analyses", dict(request_id=str(uuid4()), expected_revision=1, mock=True))[1]
            return ticket["id"], row["id"]
        body = dict(expected_revision=1, category="other", team_id=None, priority="medium", status="in_progress", escalated=False)
        identity, analysis = prepared("VPN jeden")
        self.assertEqual(self.request("PATCH", f"/desk/api/tickets/{identity}/work", body)[0], 200)
        self.assertEqual(self.request("POST", f"/desk/api/analyses/{analysis}/review", dict(decision="accept", expected_revision=2))[0], 200)
        identity, analysis = prepared("VPN dwa")
        before = self.request("GET", f"/desk/api/tickets/{identity}")[1]["sla"]
        self.assertEqual(self.request("PATCH", f"/desk/api/tickets/{identity}/work", dict(body, priority="high"))[0], 200)
        after = self.request("GET", f"/desk/api/tickets/{identity}")[1]
        self.assertEqual(after["analyses"][0]["review"], "stale")
        self.assertLess(after["sla"]["resolution_due"], before["resolution_due"])

    def test_local_boundary_validation_and_secret_redaction(self):
        self.assertEqual(self.request("GET", "/desk", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/tickets", {"title": "Injected", "description": "x"}, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/desk/api/teams", {"name": "x" * 270000})[0], 413)
        self.assertEqual(self.request("PATCH", f"/desk/api/tickets/{self.ticket['id']}/work", {"expected_revision": 1})[0], 422)
        self.assertEqual(self.request("GET", "/desk/assets/../.env")[0], 404)
        self.settings(live_enabled=True)
        self.request("PATCH", f"/tickets/{self.ticket['id']}", {"description": "VPN password=private-value user@example.org"})
        self.analyze(mock=False)
        text = self.generate.call_args.args[0]
        self.assertNotIn("private-value", text); self.assertNotIn("user@example.org", text)


if __name__ == "__main__": unittest.main()
