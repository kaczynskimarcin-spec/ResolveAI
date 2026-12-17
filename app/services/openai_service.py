"""Standalone Responses API client; independent of ticket CRUD and the database."""

import os
from pathlib import Path

from dotenv import dotenv_values
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, OpenAI

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
REQUEST_TIMEOUT = 30.0


class OpenAIServiceError(RuntimeError):
    """Safe error message without the SDK request, response body or credentials."""


class OpenAIConfigurationError(OpenAIServiceError):
    pass


class OpenAIServiceTimeoutError(OpenAIServiceError):
    pass


def generate_text(prompt: str, *, max_output_tokens: int = 256) -> str:
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt must be a non-empty string.")
    if type(max_output_tokens) is not int or max_output_tokens < 16:
        raise ValueError("max_output_tokens must be an integer of at least 16.")

    settings = dotenv_values(ENV_FILE)
    api_key = (os.environ.get("OPENAI_API_KEY", settings.get("OPENAI_API_KEY")) or "").strip()
    model = (os.environ.get("OPENAI_MODEL", settings.get("OPENAI_MODEL")) or "").strip()
    if not api_key or not model:
        raise OpenAIConfigurationError("Set OPENAI_API_KEY and OPENAI_MODEL in .env or the environment.")

    try:
        with OpenAI(
            api_key=api_key,
            base_url="https://api.openai.com/v1",
            timeout=REQUEST_TIMEOUT,
            max_retries=0,
        ) as client:
            response = client.responses.create(
                model=model,
                input=prompt,
                max_output_tokens=max_output_tokens,
                store=False,
            )
    except APITimeoutError:
        raise OpenAIServiceTimeoutError("OpenAI request timed out.") from None
    except APIConnectionError:
        raise OpenAIServiceError("Could not connect to OpenAI.") from None
    except APIStatusError as error:
        raise OpenAIServiceError(f"OpenAI API returned HTTP {error.status_code}.") from None
    except APIError:
        raise OpenAIServiceError("OpenAI API request failed.") from None

    if response.status != "completed":
        raise OpenAIServiceError("OpenAI response was not completed.")
    if not response.output_text.strip():
        raise OpenAIServiceError("OpenAI returned no text.")
    return response.output_text
