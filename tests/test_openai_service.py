import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx2
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError

from app.services.openai_service import (
    ENV_FILE,
    OpenAIConfigurationError,
    OpenAIServiceError,
    OpenAIServiceTimeoutError,
    generate_response,
    generate_text,
)


class OpenAIServiceTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {}, clear=True).start()
        self.settings = patch(
            "app.services.openai_service.dotenv_values",
            return_value={"OPENAI_API_KEY": "test-api-key", "OPENAI_MODEL": "test-model"},
        ).start()
        self.sdk = patch("app.services.openai_service.OpenAI").start()
        self.client = self.sdk.return_value.__enter__.return_value
        self.request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
        self.client.responses.create.return_value = SimpleNamespace(status="completed", output_text="OK")

    def test_responses_api_uses_dotenv_and_bounded_request(self):
        self.assertEqual(generate_text("Say OK"), "OK")
        self.settings.assert_called_once_with(ENV_FILE)
        self.sdk.assert_called_once_with(
            api_key="test-api-key", base_url="https://api.openai.com/v1", timeout=30.0, max_retries=0,
        )
        self.client.responses.create.assert_called_once_with(
            model="test-model", input="Say OK", max_output_tokens=256, store=False,
        )
        self.sdk.return_value.__exit__.assert_called_once()

    def test_environment_overrides_dotenv(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "environment-key", "OPENAI_MODEL": "environment-model"}):
            generate_text("Say OK", max_output_tokens=32)
        self.assertEqual(self.sdk.call_args.kwargs["api_key"], "environment-key")
        self.assertEqual(self.client.responses.create.call_args.kwargs["model"], "environment-model")
        self.assertEqual(self.client.responses.create.call_args.kwargs["max_output_tokens"], 32)

    def test_strict_schema_is_sent_and_model_change_blocks_before_network(self):
        schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
        generate_response("Ticket", instructions="Rules", response_schema=schema, expected_model="test-model")
        self.assertEqual(self.client.responses.create.call_args.kwargs["text"], {
            "format": {"type": "json_schema", "name": "ticket_analysis", "strict": True, "schema": schema},
        })
        self.sdk.reset_mock()
        with self.assertRaises(OpenAIConfigurationError):
            generate_response("Ticket", expected_model="changed-model")
        self.sdk.assert_not_called()

    def test_detailed_response_preserves_usage_and_system_instructions(self):
        self.client.responses.create.return_value = SimpleNamespace(
            status="completed", output_text="Detailed answer", model="test-model-2026-12-17",
            usage=SimpleNamespace(input_tokens=100, output_tokens=20, total_tokens=120,
                                  input_tokens_details=SimpleNamespace(cached_tokens=40)),
            incomplete_details=None,
        )
        with patch("app.services.openai_service.perf_counter", side_effect=[10.0, 10.25]):
            result = generate_response("Ticket", instructions="System instructions", max_output_tokens=64)
        self.client.responses.create.assert_called_once_with(
            model="test-model", input="Ticket", instructions="System instructions",
            service_tier="default", max_output_tokens=64, store=False,
        )
        self.assertEqual((result.text, result.model, result.elapsed_ms), ("Detailed answer", "test-model-2026-12-17", 250.0))
        self.assertEqual((result.input_tokens, result.output_tokens, result.total_tokens, result.cached_input_tokens), (100, 20, 120, 40))

    def test_detailed_response_exposes_incomplete_usage_without_retry(self):
        self.client.responses.create.return_value = SimpleNamespace(
            status="incomplete", output_text="", model="test-model",
            usage=SimpleNamespace(input_tokens=10, output_tokens=16, total_tokens=26,
                                  input_tokens_details=SimpleNamespace(cached_tokens=0)),
            incomplete_details=SimpleNamespace(reason="max_output_tokens"),
        )
        result = generate_response("Ticket", instructions="", max_output_tokens=16)
        self.assertEqual((result.status, result.incomplete_reason, result.output_tokens), ("incomplete", "max_output_tokens", 16))
        self.client.responses.create.assert_called_once()

    def test_missing_configuration_does_not_send_request(self):
        for field in ("OPENAI_API_KEY", "OPENAI_MODEL"):
            for value in (None, "", "   "):
                with self.subTest(field=field, value=value):
                    self.settings.return_value = {"OPENAI_API_KEY": "test-api-key", "OPENAI_MODEL": "test-model", field: value}
                    with self.assertRaises(OpenAIConfigurationError):
                        generate_text("Say OK")
        self.sdk.assert_not_called()

    def test_invalid_input_does_not_send_request(self):
        for prompt in ("", "   ", None, 123):
            with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                generate_text(prompt)
        for limit in (0, 15, -1, True, 32.5):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                generate_text("Say OK", max_output_tokens=limit)
        self.sdk.assert_not_called()

    def test_timeout_is_safe_and_client_is_closed(self):
        self.client.responses.create.side_effect = APITimeoutError(request=self.request)
        with self.assertRaises(OpenAIServiceTimeoutError) as caught:
            generate_text("Say OK")
        self.assertEqual(str(caught.exception), "OpenAI request timed out.")
        self.assertTrue(caught.exception.__suppress_context__)
        self.sdk.return_value.__exit__.assert_called_once()

    def test_connection_error_does_not_expose_sdk_message(self):
        self.client.responses.create.side_effect = APIConnectionError(message="test-api-key", request=self.request)
        with self.assertRaises(OpenAIServiceError) as caught:
            generate_text("Say OK")
        self.assertEqual(str(caught.exception), "Could not connect to OpenAI.")
        self.assertNotIn("test-api-key", str(caught.exception))

    def test_api_status_errors_are_sanitized(self):
        for status in (400, 401, 403, 429, 500, 503):
            with self.subTest(status=status):
                response = httpx2.Response(status, request=self.request)
                self.client.responses.create.side_effect = APIStatusError(
                    "test-api-key", response=response, body={"error": "test-api-key"},
                )
                with self.assertRaises(OpenAIServiceError) as caught:
                    generate_text("Say OK")
                self.assertEqual(str(caught.exception), f"OpenAI API returned HTTP {status}.")
                self.assertNotIn("test-api-key", str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)

    def test_other_sdk_error_is_sanitized(self):
        self.client.responses.create.side_effect = APIError("test-api-key", request=self.request, body=None)
        with self.assertRaises(OpenAIServiceError) as caught:
            generate_text("Say OK")
        self.assertEqual(str(caught.exception), "OpenAI API request failed.")

    def test_incomplete_or_failed_response_is_not_returned_as_success(self):
        for status in ("incomplete", "failed", "cancelled"):
            with self.subTest(status=status):
                self.client.responses.create.return_value = SimpleNamespace(status=status, output_text="Partial")
                with self.assertRaisesRegex(OpenAIServiceError, "not completed"):
                    generate_text("Say OK")

    def test_empty_text_is_reported_as_error(self):
        for text in ("", "   "):
            with self.subTest(text=text):
                self.client.responses.create.return_value = SimpleNamespace(status="completed", output_text=text)
                with self.assertRaisesRegex(OpenAIServiceError, "no text"):
                    generate_text("Say OK")


if __name__ == "__main__":
    unittest.main()
