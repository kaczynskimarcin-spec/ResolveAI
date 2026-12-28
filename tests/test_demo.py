"""Synthetic dataset checks and isolated PostgreSQL/HTTP demo smoke tests. No API billing."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.config import get_database_url
from app.desk import overview
from app.desk_models import Analysis, AuditEvent, DeskSettings, KnowledgeChunk, KnowledgeDocument, Team, TicketWork
from app.models import TicketRecord
from scripts.seed_demo import CATALOG, EXPECTED, ROOT, demo_environment, demo_url, load_dataset, populate, prepare_demo


class DemoDatasetTests(unittest.TestCase):
    def test_exact_counts_unique_cases_and_all_categories(self):
        catalog, fingerprint = load_dataset()
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))["cases"]
        self.assertEqual([len(catalog[key]) for key in ("teams", "knowledge", "tickets")], [6, 20, 50])
        self.assertEqual(len(fingerprint), 64)
        self.assertEqual(Counter(row["category"] for row in expected), dict(access=10, network=9, hardware=9, software=10, security=8, other=4))
        self.assertEqual(Counter(row["priority"] for row in expected), dict(high=17, medium=23, low=10))
        self.assertTrue(any("P1" in row["title"] for row in catalog["tickets"]))
        self.assertTrue(any("ignore" in row["description"].lower() or "zignoruj" in row["description"].lower() for row in catalog["tickets"]))

    def test_input_tickets_never_contain_label_fields(self):
        catalog, _ = load_dataset()
        for ticket in catalog["tickets"]:
            self.assertEqual(set(ticket), {"key", "title", "description"})
        for document in catalog["knowledge"]:
            self.assertNotIn("ticket_key", document["content"])

    def test_unsafe_database_names_source_reuse_and_remote_hosts_are_rejected(self):
        source = get_database_url()
        for name in (source.database, "postgres", "n8n", "resolveai", "resolveai_demo; DROP", "../resolveai_demo"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                demo_url(source, name)
        with self.assertRaises(ValueError): demo_url(source.set(host="example.org"))

    def test_missing_evaluation_case_fails_before_seed(self):
        with tempfile.TemporaryDirectory() as directory:
            expected = json.loads(EXPECTED.read_text(encoding="utf-8")); expected["cases"].pop()
            path = Path(directory) / "expected.json"; path.write_text(json.dumps(expected), encoding="utf-8")
            with self.assertRaises(ValueError): load_dataset(CATALOG, path)


class DemoIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = get_database_url()
        cls.admin = psycopg.connect(host=cls.source.host, port=cls.source.port or 5432, dbname="postgres", user="n8n", password=os.environ["POSTGRES_PASSWORD"], autocommit=True)
        cls.addClassCleanup(cls.admin.close)
        cls.original_name = "resolveai_demo_control_" + uuid4().hex[:16]
        cls.target_name = "resolveai_demo_test_" + uuid4().hex[:16]
        cls.admin.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(cls.original_name), sql.Identifier(cls.source.username)))
        cls.addClassCleanup(cls.cleanup_databases)
        cls.control_url = cls.source.set(database=cls.original_name)
        result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=dict(os.environ, DATABASE_URL=cls.control_url.render_as_string(hide_password=False)), capture_output=True, timeout=90)
        if result.returncode: raise RuntimeError("Control migration failed")
        cls.control = create_engine(cls.control_url); cls.addClassCleanup(cls.control.dispose)
        with Session(cls.control) as session:
            session.add(TicketRecord(title="Real-control-sentinel", description="Must remain separate", status="new", priority="low")); session.commit()
            cls.before = overview(session)
        cls.temporary = tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.temporary.cleanup)
        cls.manifest_path = Path(cls.temporary.name) / "manifest.json"
        cls.url, cls.manifest = prepare_demo(cls.control_url, cls.target_name, manifest_path=cls.manifest_path)
        cls.engine = create_engine(cls.url); cls.addClassCleanup(cls.engine.dispose)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0)); cls.port = listener.getsockname()[1]
        cls.log = tempfile.TemporaryFile(); cls.addClassCleanup(cls.log.close)
        cls.process = subprocess.Popen([sys.executable, "-m", "uvicorn", "scripts.demo_app:app", "--host", "127.0.0.1", "--port", str(cls.port), "--log-level", "warning"], cwd=ROOT,
            env=demo_environment(cls.url), stdout=cls.log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        cls.addClassCleanup(cls.stop)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if cls.process.poll() is not None: raise RuntimeError("Demo process stopped before startup")
            try:
                if cls.request("GET", "/health")[0] == 200: return
            except (URLError, TimeoutError, ConnectionError): time.sleep(.1)
        raise RuntimeError("Demo process did not start")

    @classmethod
    def cleanup_databases(cls):
        for name in (cls.target_name, cls.original_name):
            if not name.startswith(("resolveai_demo_test_", "resolveai_demo_control_")):
                raise RuntimeError("Unsafe test database cleanup target")
            cls.admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))

    @classmethod
    def stop(cls):
        cls.process.terminate()
        try: cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired: cls.process.kill(); cls.process.wait(timeout=10)

    @classmethod
    def request(cls, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(f"http://127.0.0.1:{cls.port}" + path, data=data, method=method)
        if data is not None: request.add_header("Content-Type", "application/json")
        try: response = build_opener(ProxyHandler({})).open(request, timeout=20)
        except HTTPError as error: response = error
        with response:
            content = response.read()
            return response.status, json.loads(content) if "application/json" in response.headers.get("Content-Type", "") else content.decode()

    def test_seed_counts_markers_timelines_and_no_fabricated_ai_results(self):
        with Session(self.engine) as session:
            for model, count in ((Team, 6), (KnowledgeDocument, 20), (TicketRecord, 50)):
                self.assertEqual(session.scalar(select(func.count()).select_from(model)), count)
            self.assertGreaterEqual(session.scalar(select(func.count()).select_from(KnowledgeChunk)), 20)
            self.assertEqual(dict(session.execute(select(TicketRecord.status, func.count()).group_by(TicketRecord.status)).all()), dict(new=20, in_progress=20, resolved=10))
            visible = [text for model, fields in ((TicketRecord, ("title", "description")), (Team, ("name", "description")), (KnowledgeDocument, ("title", "content")))
                       for row in session.scalars(select(model)) for text in (getattr(row, field) for field in fields)]
            self.assertFalse([text for text in visible if re.search(r"\bdemo\b|\bmock\b|fikcyj|[\u2013\u2014]", text, re.I)])
            for row in session.scalars(select(TicketRecord)):
                self.assertGreaterEqual(row.updated_at, row.created_at)
                self.assertEqual(row.resolved_at is not None, row.status == "resolved")
            ai_rows = session.scalar(select(func.count()).select_from(Analysis).where(Analysis.mock.is_(False)))
            self.assertEqual(ai_rows, 0)
            self.assertNotIn("rationale", self.request("GET", "/tickets")[1][0])

    def test_idempotent_seed_keeps_ids_counts_and_operator_edits(self):
        with Session(self.engine) as session:
            row = session.get(TicketRecord, self.manifest["tickets"]["T001"])
            row.title = "Operator edited ticket"; session.commit()
        _, manifest = prepare_demo(self.control_url, self.target_name, manifest_path=self.manifest_path)
        self.assertEqual(manifest, self.manifest)
        with Session(self.engine) as session:
            self.assertIn("Operator edited", session.get(TicketRecord, self.manifest["tickets"]["T001"]).title)
        self.assertEqual(self.request("GET", "/desk/api/tickets")[1]["total"], 50)

    def test_real_kpis_and_data_remain_unchanged(self):
        with Session(self.control) as session:
            self.assertEqual(overview(session), self.before)
            self.assertEqual(session.scalar(select(func.count()).select_from(TicketRecord)), 1)
            self.assertEqual(session.scalar(select(func.count()).select_from(Team)), 0)
        demo_kpi = self.request("GET", "/desk/api/overview")[1]
        self.assertEqual(demo_kpi["total_tickets"], 50)
        self.assertEqual(demo_kpi["data_scope"], "demo")
        self.assertTrue(demo_kpi["synthetic"])

    def test_product_pages_and_billing_guards_on_all_paid_entrypoints(self):
        for path in ("/desk", "/playground"):
            status, body = self.request("GET", path)
            self.assertEqual(status, 200); self.assertNotIn("[DEMO]", body); self.assertNotIn("demo-banner", body)
        ticket = self.request("GET", f"/desk/api/tickets/{self.manifest['tickets']['T002']}")[1]["ticket"]
        for path in (f"/desk/api/tickets/{ticket['id']}/analyses", f"/desk/api/tickets/{ticket['id']}/analyses/"):
            self.assertEqual(self.request("POST", path, dict(request_id=str(uuid4()), expected_revision=ticket["revision"], mock=False))[0], 403)
        self.assertEqual(self.request("POST", "/playground/generate", dict(ticket="VPN", mock=False))[0], 403)
        _, settings = self.request("GET", "/desk/api/settings")
        for change in (dict(live_enabled=True), dict(daily_budget_usd=1), dict(request_cap_usd=.01), dict(automation_mock=False)):
            self.assertEqual(self.request("PUT", "/desk/api/settings", dict(settings, **change))[0], 403)
        self.assertEqual(self.request("PUT", "/desk/api/settings", settings)[0], 200)
        self.assertEqual(self.request("POST", "/playground/generate", dict(ticket="VPN", mock=True))[1]["estimated_cost_usd"], 0)
        # Only the demo process has a blank API key, the parent environment is untouched.
        self.assertEqual(demo_environment(self.url)["OPENAI_API_KEY"], "")

    def test_openai_mode_needs_a_key_and_a_known_price_and_can_be_switched_off(self):
        from unittest.mock import patch
        from scripts.start import openai_configuration, select_mode
        for key, model in (("", "gpt-6-luna"), ("test-key", ""), ("test-key", "unknown-model")):
            with patch.dict(os.environ, OPENAI_API_KEY=key, OPENAI_MODEL=model), self.assertRaises(ValueError) as failure:
                openai_configuration()
            self.assertNotIn("test-key", str(failure.exception))
        with patch.dict(os.environ, OPENAI_API_KEY="test-key", OPENAI_MODEL="gpt-6-luna"):
            self.assertEqual(openai_configuration(), ("test-key", "gpt-6-luna"))
        enabled = demo_environment(self.url, ("test-key", "gpt-6-luna"))
        self.assertEqual((enabled["RESOLVEAI_AI"], enabled["OPENAI_API_KEY"]), ("true", "test-key"))
        fields = ("live_enabled", "portal_live_enabled", "automation_mock", "daily_budget_usd", "request_cap_usd")
        read = lambda: tuple(self.request("GET", "/desk/api/settings")[1][name] for name in fields)
        self.addCleanup(select_mode, self.url, False)
        select_mode(self.url, True); self.assertEqual(read(), (True, True, False, 1, .03))
        select_mode(self.url, False); self.assertEqual(read(), (False, False, True, 0, 0))

    def test_rag_works_and_mock_analysis_has_no_expected_answers_in_sources(self):
        sources = self.request("GET", "/desk/api/search?q=VPN")[1]
        self.assertTrue(sources)
        self.assertTrue(any("VPN" in source["title"] for source in sources))
        ticket = self.request("GET", f"/desk/api/tickets/{self.manifest['tickets']['T010']}")[1]["ticket"]
        status, result = self.request("POST", f"/desk/api/tickets/{ticket['id']}/analyses", dict(request_id=str(uuid4()), expected_revision=ticket["revision"], mock=True))
        self.assertEqual((status, result["mock"], result["cost_usd"]), (200, True, 0))
        self.assertNotIn("rationale", json.dumps(result["sources"]))

    def test_nonempty_unmarked_database_is_never_overwritten(self):
        catalog, fingerprint = load_dataset()
        with self.assertRaises(ValueError): populate(self.control, catalog, fingerprint)
        with self.assertRaises(ValueError): prepare_demo(self.source, self.original_name, manifest_path=self.manifest_path)
        with Session(self.control) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(TicketRecord)), 1)


if __name__ == "__main__": unittest.main()
