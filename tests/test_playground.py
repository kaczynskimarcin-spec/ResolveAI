from dataclasses import replace
import json
import socket
import threading
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
import uvicorn

from app.playground import ASSETS, router
from app.services.openai_pricing import estimate_cost_usd
from app.services.openai_service import (
    GenerationResult, OpenAIConfigurationError, OpenAIServiceError, OpenAIServiceTimeoutError,
)


class PlaygroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = FastAPI()
        app.include_router(router)
        app.mount("/playground/assets", StaticFiles(directory=ASSETS))
        cls.socket = socket.socket()
        cls.socket.bind(("127.0.0.1", 0))
        cls.url = f"http://127.0.0.1:{cls.socket.getsockname()[1]}"
        cls.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
        cls.thread = threading.Thread(target=cls.server.run, kwargs={"sockets": [cls.socket]}, daemon=True)
        cls.addClassCleanup(cls.stop)
        cls.thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                if cls.request("GET", "/playground")[0] == 200:
                    return
            except (URLError, TimeoutError, ConnectionError):
                time.sleep(0.05)
        raise RuntimeError("Playground test server did not start")

    @classmethod
    def stop(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=10)
        cls.socket.close()

    @classmethod
    def request(cls, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        request = Request(cls.url + path, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            response = build_opener(ProxyHandler({})).open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            return response.code, response.headers, response.read()

    def setUp(self):
        self.result = GenerationResult("Answer", "gpt-6-luna", 250.0, 100, 10, 110, 20, "completed")
        mock = patch("app.playground.generate_response", return_value=self.result)
        self.generate = mock.start()
        self.addCleanup(mock.stop)

    def post(self, **payload):
        status, headers, body = self.request("POST", "/playground/generate", payload)
        return status, headers, json.loads(body)

    def test_page_and_assets_never_generate_and_env_is_not_exposed(self):
        for path in ("/playground", "/playground/assets/style.css", "/playground/assets/playground.js"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)[0], 200)
        self.assertIn("script-src 'self'", self.request("GET", "/playground")[1]["Content-Security-Policy"])
        for path in ("/playground/assets/.env", "/playground/assets/../.env", "/.env"):
            self.assertEqual(self.request("GET", path)[0], 404)
        self.generate.assert_not_called()

    def test_default_mock_is_free_and_output_limit_is_respected(self):
        status, headers, body = self.post(ticket="Example ticket", max_output_tokens=16)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertTrue(body["mock"])
        self.assertEqual(body["estimated_cost_usd"], 0)
        self.assertEqual(body["usage_source"], "simulated")
        self.assertLessEqual(body["output_tokens"], 16)
        self.assertIsNone(body["pricing_date"])
        self.generate.assert_not_called()

    def test_real_mode_passes_instructions_and_reports_api_usage(self):
        status, _, body = self.post(ticket="Example ticket", instructions="System instruction", mock=False, max_output_tokens=128)
        self.assertEqual(status, 200)
        self.generate.assert_called_once_with("Example ticket", instructions="System instruction", max_output_tokens=128)
        self.assertEqual((body["text"], body["model"], body["elapsed_ms"]), ("Answer", "gpt-6-luna", 250))
        self.assertEqual((body["input_tokens"], body["output_tokens"], body["cached_input_tokens"], body["total_tokens"]), (100, 10, 20, 110))
        self.assertAlmostEqual(body["estimated_cost_usd"], 0.0000132)
        self.assertEqual(body["usage_source"], "api")
        self.assertFalse(body["mock"])

    def test_invalid_requests_never_call_openai(self):
        invalid = [
            {}, {"ticket": " "}, {"ticket": "x" * 20001}, {"ticket": "Ticket", "instructions": "x" * 10001},
            *({"ticket": "Ticket", "max_output_tokens": value} for value in (15, 4097, True, 32.5)),
            {"ticket": "Ticket", "mock": "false"}, {"ticket": "Ticket", "model": "other"},
            {"ticket": "Ticket", "api_key": "fake-value"},
        ]
        for payload in invalid:
            with self.subTest(payload=str(payload)[:80]):
                self.assertEqual(self.post(**payload)[0], 422)
        self.generate.assert_not_called()

    def test_errors_are_safe_and_not_retried(self):
        for error, expected in (
            (OpenAIConfigurationError("private configuration"), 503),
            (OpenAIServiceTimeoutError("private timeout"), 504),
            (OpenAIServiceError("private SDK error"), 502),
        ):
            with self.subTest(status=expected):
                self.generate.side_effect = error
                self.generate.reset_mock()
                status, _, body = self.post(ticket="Ticket", mock=False)
                self.assertEqual(status, expected)
                self.assertNotIn("private", json.dumps(body))
                self.generate.assert_called_once()

    def test_unknown_price_or_missing_usage_is_not_fabricated(self):
        for result in (replace(self.result, model="unpriced-model"), replace(self.result, input_tokens=None)):
            with self.subTest(model=result.model):
                self.generate.return_value = result
                status, _, body = self.post(ticket="Ticket", mock=False)
                self.assertEqual(status, 200)
                self.assertIsNone(body["estimated_cost_usd"])
                self.assertIn("Brak wyceny", body["cost_note"])

    def test_incomplete_response_preserves_usage_and_cost(self):
        self.generate.return_value = replace(self.result, text="", status="incomplete", incomplete_reason="max_output_tokens")
        status, _, body = self.post(ticket="Ticket", mock=False)
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "incomplete")
        self.assertEqual(body["incomplete_reason"], "max_output_tokens")
        self.assertGreater(body["estimated_cost_usd"], 0)


class PricingTests(unittest.TestCase):
    def test_cached_input_is_discounted_not_counted_twice(self):
        self.assertAlmostEqual(estimate_cost_usd("gpt-6-luna", 100, 10, 20), 0.0000132)

    def test_dated_snapshot_uses_verified_base_rate(self):
        self.assertEqual(estimate_cost_usd("gpt-6-luna-2026-12-17", 100, 10, 20), estimate_cost_usd("gpt-6-luna", 100, 10, 20))

    def test_unknown_or_invalid_usage_has_no_estimate(self):
        for args in (("unknown", 1, 1, 0), ("gpt-6-luna", None, 1, 0), ("gpt-6-luna", 1, 1, 2), ("gpt-6-luna", -1, 1, 0)):
            with self.subTest(args=args):
                self.assertIsNone(estimate_cost_usd(*args))


if __name__ == "__main__":
    unittest.main()
