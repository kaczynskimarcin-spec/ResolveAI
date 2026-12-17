from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

from app.services.openai_service import (
    OpenAIConfigurationError,
    OpenAIServiceError,
    OpenAIServiceTimeoutError,
)
from scripts.check_openai import SMOKE_PROMPT, main


class OpenAIConnectionCheckTests(unittest.TestCase):
    def test_one_request_and_safe_success_output(self):
        output = StringIO()
        hidden_output = "sk-" + "x" * 40
        with patch("scripts.check_openai.generate_text", return_value=hidden_output) as generate:
            with redirect_stdout(output):
                result = main()
        self.assertEqual(result, 0)
        generate.assert_called_once_with(SMOKE_PROMPT, max_output_tokens=256)
        self.assertEqual(output.getvalue(), "OpenAI Responses API connection: OK\n")
        self.assertNotIn(hidden_output, output.getvalue())

    def assert_check_fails(self, error):
        output, errors = StringIO(), StringIO()
        with patch("scripts.check_openai.generate_text", side_effect=error) as generate:
            with redirect_stdout(output), redirect_stderr(errors):
                result = main()
        self.assertEqual(result, 1)
        generate.assert_called_once_with(SMOKE_PROMPT, max_output_tokens=256)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(errors.getvalue(), f"OpenAI connection check failed: {error}\n")
        self.assertNotIn("Traceback", errors.getvalue())

    def test_missing_configuration_returns_failure(self):
        self.assert_check_fails(OpenAIConfigurationError("Set OPENAI_API_KEY and OPENAI_MODEL in .env or the environment."))

    def test_timeout_returns_failure_without_retry(self):
        self.assert_check_fails(OpenAIServiceTimeoutError("OpenAI request timed out."))

    def test_api_error_returns_failure_without_retry(self):
        self.assert_check_fails(OpenAIServiceError("OpenAI API returned HTTP 401."))


if __name__ == "__main__":
    unittest.main()
