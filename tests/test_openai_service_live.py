"""Explicitly opt-in smoke test: one bounded request, no retries or ticket data."""

import os
import unittest

from app.services.openai_service import generate_text


@unittest.skipUnless(os.getenv("RUN_OPENAI_LIVE_TEST") == "1", "Real API calls require explicit opt-in")
class OpenAIServiceLiveTests(unittest.TestCase):
    def test_one_real_responses_request(self):
        text = generate_text("Reply with the single word OK.", max_output_tokens=256)
        self.assertTrue(text.strip())


if __name__ == "__main__":
    unittest.main()
