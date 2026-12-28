"""Real PostgreSQL and HTTP integration tests using an isolated temporary database."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

import psycopg
from psycopg import sql

from app.config import get_database_url

ROOT = Path(__file__).resolve().parents[1]


class TicketPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        url = get_database_url()
        cls.admin = psycopg.connect(
            host=url.host, port=url.port or 5432, dbname="postgres", user="n8n",
            password=os.environ["POSTGRES_PASSWORD"], autocommit=True,
        )
        cls.addClassCleanup(cls.admin.close)
        cls.test_name = "resolveai_test_" + uuid4().hex
        cls.admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(cls.test_name), sql.Identifier(url.username)
            )
        )
        cls.addClassCleanup(cls.drop_database)
        cls.test_url = url.set(database=cls.test_name)
        cls.environment = dict(os.environ, RESOLVEAI_ENV='test', AUTH_COOKIE_SECURE='false', DATABASE_URL=cls.test_url.render_as_string(hide_password=False))
        cls.run_alembic("upgrade", "head")
        cls.log = tempfile.TemporaryFile(mode="w+b")
        cls.addClassCleanup(cls.log.close)
        cls.process = None
        cls.addClassCleanup(cls.stop_backend)
        cls.start_backend()

    @classmethod
    def drop_database(cls) -> None:
        cls.admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(cls.test_name)))

    @classmethod
    def run_alembic(cls, *arguments: str) -> str:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *arguments], cwd=ROOT, env=cls.environment,
            capture_output=True, text=True, timeout=90,
        )
        if result.returncode:
            raise RuntimeError(f"Alembic failed: {result.stdout}\n{result.stderr}")
        return result.stdout

    @classmethod
    def connect(cls):
        url = cls.test_url
        return psycopg.connect(
            host=url.host, port=url.port or 5432, dbname=url.database,
            user=url.username, password=url.password,
        )

    @classmethod
    def start_backend(cls) -> None:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        cls.base_url = f"http://127.0.0.1:{port}"
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", str(port), "--log-level", "warning", "--no-access-log"],
            cwd=ROOT, env=cls.environment, stdout=cls.log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if cls.process.poll() is not None:
                cls.log.seek(0)
                raise RuntimeError(cls.log.read().decode("utf-8", errors="replace"))
            try:
                if cls.request("GET", "/health") == (200, {"status": "ok"}):
                    return
            except (URLError, TimeoutError, ConnectionError):
                pass
            time.sleep(0.05)
        raise RuntimeError("Backend did not start within 60 seconds")

    @classmethod
    def stop_backend(cls) -> None:
        if cls.process is not None and cls.process.poll() is None:
            cls.process.terminate()
            try:
                cls.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.process.kill()
                cls.process.wait(timeout=10)

    @classmethod
    def request(cls, method, path, payload=None, *, raw=False):
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(cls.base_url + path, data=body, method=method)
        if body is not None:
            request.add_header("Content-Type", "application/json")
        try:
            response = build_opener(ProxyHandler({})).open(request, timeout=20)
        except HTTPError as error:
            response = error
        with response:
            body = response.read()
            if raw:
                return response.code, body
            return response.code, json.loads(body.decode("utf-8")) if body else None

    def setUp(self) -> None:
        with self.connect() as connection:
            connection.execute("TRUNCATE TABLE tickets RESTART IDENTITY CASCADE")

    def test_health_and_existing_routes(self):
        self.assertEqual(self.request("GET", "/health"), (200, {"status": "ok"}))
        status, schema = self.request("GET", "/openapi.json")
        self.assertEqual(status, 200)
        self.assertTrue({"/health", "/tickets", "/tickets/{ticket_id}", "/playground/generate"} <= set(schema["paths"]))
        self.assertTrue(all(path.startswith(("/desk/api/", "/portal/api/", "/auth/")) for path in set(schema["paths"]) - {"/health", "/ready", "/tickets", "/tickets/{ticket_id}", "/playground/generate"}))
        self.assertEqual(set(schema["paths"]["/tickets"]), {"get", "post"})
        operations = schema["paths"]["/tickets/{ticket_id}"]
        self.assertEqual(set(operations), {"get", "patch", "delete"})
        self.assertNotIn("content", operations["delete"]["responses"]["204"])

    def test_get_ticket_by_id(self):
        status, created = self.request(
            "POST", "/tickets", {"title": "Read by ID", "description": "Details"}
        )
        self.assertEqual(status, 201)
        self.assertEqual(self.request("GET", f"/tickets/{created['id']}"), (200, created))

    def test_patch_only_supplied_fields(self):
        payload = {
            "title": "Original title", "description": "Original description",
            "status": "in_progress", "priority": "high",
        }
        status, created = self.request("POST", "/tickets", payload)
        self.assertEqual(status, 201)
        path = f"/tickets/{created['id']}"
        expected = dict(created, title="Updated title")
        self.assertEqual(self.request("PATCH", path, {"title": expected["title"]}), (200, expected))
        self.assertEqual(self.request("GET", path), (200, expected))
        self.assertEqual(self.request("GET", "/tickets"), (200, [expected]))
        with self.connect() as connection:
            row = connection.execute(
                "SELECT title, description, status, priority FROM tickets WHERE id = %s",
                (created["id"],),
            ).fetchone()
        self.assertEqual(row, (expected["title"], payload["description"], "in_progress", "high"))

    def test_patch_each_field_and_empty_payload(self):
        status, created = self.request(
            "POST", "/tickets", {"title": "Issue", "description": "Details"}
        )
        self.assertEqual(status, 201)
        path = f"/tickets/{created['id']}"
        expected = dict(created)
        for field, value in (
            ("title", "\u017b" * 100), ("description", "Changed description"),
            ("status", "resolved"), ("priority", "low"),
        ):
            with self.subTest(field=field):
                expected[field] = value
                self.assertEqual(self.request("PATCH", path, {field: value}), (200, expected))
                self.assertEqual(self.request("GET", path), (200, expected))
        self.assertEqual(self.request("PATCH", path, {}), (200, expected))
        defaults = {"status": "new", "priority": "medium"}
        expected.update(defaults)
        self.assertEqual(self.request("PATCH", path, defaults), (200, expected))

    def test_patch_validation_does_not_change_ticket(self):
        status, created = self.request(
            "POST", "/tickets", {"title": "Original title", "description": "Details"}
        )
        self.assertEqual(status, 201)
        path = f"/tickets/{created['id']}"
        invalid = [
            {"title": ""}, {"title": "x" * 101}, {"description": ""},
            {"status": "invalid"}, {"priority": "invalid"}, {"title": 123},
            {"id": 9999}, {"unknown_field": "value"},
            {"title": "Must not be written", "status": "invalid"},
            *({field: None} for field in ("title", "description", "status", "priority")),
            [],
        ]
        for payload in invalid:
            with self.subTest(payload=payload):
                code, body = self.request("PATCH", path, payload)
                self.assertEqual(code, 422)
                self.assertIsInstance(body["detail"], list)
                self.assertEqual(self.request("GET", path), (200, created))
        self.assertEqual(self.request("PATCH", path)[0], 422)
        self.assertEqual(self.request("GET", "/tickets"), (200, [created]))

    def test_missing_ticket_returns_404(self):
        expected = (404, {"detail": "Ticket not found"})
        for method in ("GET", "PATCH", "DELETE"):
            with self.subTest(method=method):
                payload = {"title": "Missing"} if method == "PATCH" else None
                self.assertEqual(self.request(method, "/tickets/9999", payload), expected)
        self.assertEqual(self.request("GET", "/tickets"), (200, []))

    def test_invalid_ticket_ids_return_422(self):
        for ticket_id in ("invalid", "0", "-1", "1.5"):
            for method in ("GET", "PATCH", "DELETE"):
                with self.subTest(ticket_id=ticket_id, method=method):
                    payload = {} if method == "PATCH" else None
                    code, body = self.request(method, f"/tickets/{ticket_id}", payload)
                    self.assertEqual(code, 422)
                    self.assertIsInstance(body["detail"], list)

    def test_delete_ticket_returns_empty_204(self):
        status, created = self.request(
            "POST", "/tickets", {"title": "Delete me", "description": "Details"}
        )
        self.assertEqual(status, 201)
        path = f"/tickets/{created['id']}"
        self.assertEqual(self.request("DELETE", path, raw=True), (204, b""))
        self.assertEqual(self.request("GET", "/tickets"), (200, []))
        for method in ("GET", "PATCH", "DELETE"):
            with self.subTest(method=method):
                payload = {} if method == "PATCH" else None
                self.assertEqual(
                    self.request(method, path, payload), (404, {"detail": "Ticket not found"})
                )
        with self.connect() as connection:
            count = connection.execute("SELECT count(*) FROM tickets").fetchone()[0]
        self.assertEqual(count, 0)

    def test_patch_and_delete_persist_after_restart(self):
        status, kept = self.request(
            "POST", "/tickets", {"title": "Keep me", "description": "Details"}
        )
        self.assertEqual(status, 201)
        status, deleted = self.request(
            "POST", "/tickets", {"title": "Delete me", "description": "Details"}
        )
        self.assertEqual(status, 201)
        expected = dict(kept, status="resolved")
        self.assertEqual(
            self.request("PATCH", f"/tickets/{kept['id']}", {"status": "resolved"}),
            (200, expected),
        )
        self.assertEqual(
            self.request("DELETE", f"/tickets/{deleted['id']}", raw=True), (204, b"")
        )
        self.stop_backend()
        self.start_backend()
        self.assertEqual(self.request("GET", f"/tickets/{kept['id']}"), (200, expected))
        self.assertEqual(
            self.request("GET", f"/tickets/{deleted['id']}"),
            (404, {"detail": "Ticket not found"}),
        )
        self.assertEqual(self.request("GET", "/tickets"), (200, [expected]))

    def test_create_read_defaults_and_server_id(self):
        self.assertEqual(self.request("GET", "/tickets"), (200, []))
        payload = {"id": 9999, "title": "Awaria drukarki", "description": "Nie drukuje"}
        status, ticket = self.request("POST", "/tickets", payload)
        self.assertEqual(status, 201)
        self.assertEqual(ticket, {"id": 1, "title": payload["title"], "description": payload["description"], "status": "new", "priority": "medium"})
        self.assertEqual(self.request("GET", "/tickets"), (200, [ticket]))
        with self.connect() as connection:
            row = connection.execute("SELECT id, title, description, status, priority FROM tickets").fetchone()
        self.assertEqual(row, (1, payload["title"], payload["description"], "new", "medium"))

    def test_explicit_fields_and_unicode(self):
        payload = {"title": "\u017b" * 100, "description": "Za\u017c\u00f3\u0142\u0107 g\u0119\u015bl\u0105 ja\u017a\u0144", "status": "resolved", "priority": "high"}
        status, ticket = self.request("POST", "/tickets", payload)
        self.assertEqual(status, 201)
        self.assertEqual(ticket, dict(payload, id=1))
        self.assertEqual(self.request("GET", "/tickets"), (200, [ticket]))

    def test_validation_does_not_write(self):
        valid = {"title": "Issue", "description": "Details"}
        invalid = [dict(valid, title=""), dict(valid, title="x" * 101), {"description": "Missing title"}, {"title": "Missing description"}, dict(valid, description=""), dict(valid, status="invalid"), dict(valid, priority="invalid")]
        for payload in invalid:
            with self.subTest(payload=payload):
                status, body = self.request("POST", "/tickets", payload)
                self.assertEqual(status, 422)
                self.assertIsInstance(body["detail"], list)
        self.assertEqual(self.request("GET", "/tickets"), (200, []))
        with self.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM tickets").fetchone()[0], 0)

    def test_50_concurrent_tickets(self):
        barrier = threading.Barrier(50)

        def create(index):
            payload = {"title": f"Concurrent {index}", "description": f"Request {index}"}
            barrier.wait(timeout=20)
            status, ticket = self.request("POST", "/tickets", payload)
            self.assertEqual(status, 201)
            self.assertEqual(ticket, dict(payload, id=ticket["id"], status="new", priority="medium"))
            return ticket

        with ThreadPoolExecutor(max_workers=50) as executor:
            created = list(executor.map(create, range(50)))
        ids = [ticket["id"] for ticket in created]
        self.assertEqual(len(set(ids)), 50)
        self.assertTrue(all(isinstance(value, int) and value > 0 for value in ids))
        expected = sorted(created, key=lambda ticket: ticket["id"])
        self.assertEqual(self.request("GET", "/tickets"), (200, expected))
        with self.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*), count(DISTINCT id) FROM tickets").fetchone(), (50, 50))

    def test_persistence_after_backend_process_restart(self):
        status, ticket = self.request("POST", "/tickets", {"title": "Persistent", "description": "Survives backend restart"})
        self.assertEqual(status, 201)
        before = self.request("GET", "/tickets")
        old_process = self.process
        self.stop_backend()
        self.assertIsNotNone(old_process.poll())
        self.start_backend()
        self.assertIsNot(self.process, old_process)
        self.assertEqual(self.request("GET", "/tickets"), before)
        status, later = self.request("POST", "/tickets", {"title": "After restart", "description": "Sequence survives"})
        self.assertEqual(status, 201)
        self.assertGreater(later["id"], ticket["id"])

    def test_migration_matches_model_and_round_trip(self):
        self.assertIn("No new upgrade operations detected", self.run_alembic("check"))
        self.stop_backend()
        try:
            self.run_alembic("downgrade", "0001_create_tickets")
            with self.connect() as connection:
                connection.execute("INSERT INTO tickets (title, description) VALUES ('Legacy ticket', 'Keep existing data')")
            self.run_alembic("upgrade", "head")
            with self.connect() as connection:
                legacy = connection.execute("SELECT title, description, created_at, updated_at, resolved_at, revision FROM tickets").fetchone()
            self.assertEqual(legacy, ("Legacy ticket", "Keep existing data", None, None, None, 1))
            self.run_alembic("downgrade", "base")
            with self.connect() as connection:
                self.assertIsNone(connection.execute("SELECT to_regclass('public.tickets')").fetchone()[0])
            self.run_alembic("upgrade", "head")
            self.assertIn("No new upgrade operations detected", self.run_alembic("check"))
        finally:
            self.start_backend()
        self.assertEqual(self.request("GET", "/tickets"), (200, []))


if __name__ == "__main__":
    unittest.main(verbosity=2)
