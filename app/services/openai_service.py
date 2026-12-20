"""Standalone Responses API client; independent of ticket CRUD and the database."""

import os
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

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


@dataclass(frozen=True)
class GenerationResult:
    text: str
    model: str
    elapsed_ms: float
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cached_input_tokens: int | None
    status: str
    incomplete_reason: str | None = None
    service_tier: str | None = None


def generate_response(
    prompt: str, *, instructions: str | None = None, max_output_tokens: int = 256,
    response_schema: dict | None = None, expected_model: str | None = None,
    _configuration: tuple[str, str] | None = None,
) -> GenerationResult:
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt must be a non-empty string.")
    if type(max_output_tokens) is not int or max_output_tokens < 16:
        raise ValueError("max_output_tokens must be an integer of at least 16.")
    if instructions is not None and not isinstance(instructions, str):
        raise ValueError("Instructions must be a string.")

    settings = dotenv_values(ENV_FILE)
    api_key = (os.environ.get("OPENAI_API_KEY", settings.get("OPENAI_API_KEY")) or "").strip()
    model = (os.environ.get("OPENAI_MODEL", settings.get("OPENAI_MODEL")) or "").strip()
    if _configuration is not None:
        api_key, model = _configuration
    if not api_key or not model:
        raise OpenAIConfigurationError("Set OPENAI_API_KEY and OPENAI_MODEL in .env or the environment.")
    if expected_model is not None and model != expected_model:
        raise OpenAIConfigurationError("OpenAI model changed; review the request budget.")

    parameters = dict(model=model, input=prompt, max_output_tokens=max_output_tokens, store=False)
    if instructions is not None:
        parameters.update(instructions=instructions, service_tier="default")
    if response_schema is not None:
        parameters["text"] = {"format": {"type": "json_schema", "name": "ticket_analysis", "strict": True, "schema": response_schema}}
    started = perf_counter()
    try:
        with OpenAI(
            api_key=api_key,
            base_url="https://api.openai.com/v1",
            timeout=REQUEST_TIMEOUT,
            max_retries=0,
        ) as client:
            response = client.responses.create(**parameters)
    except APITimeoutError:
        raise OpenAIServiceTimeoutError("OpenAI request timed out.") from None
    except APIConnectionError:
        raise OpenAIServiceError("Could not connect to OpenAI.") from None
    except APIStatusError as error:
        raise OpenAIServiceError(f"OpenAI API returned HTTP {error.status_code}.") from None
    except APIError:
        raise OpenAIServiceError("OpenAI API request failed.") from None

    elapsed_ms = round((perf_counter() - started) * 1000, 2)
    if response.status not in ("completed", "incomplete"):
        raise OpenAIServiceError("OpenAI response was not completed.")
    if response.status == "completed" and not response.output_text.strip():
        raise OpenAIServiceError("OpenAI returned no text.")
    usage = getattr(response, "usage", None)
    details = getattr(usage, "input_tokens_details", None)
    return GenerationResult(
        text=response.output_text,
        model=getattr(response, "model", model),
        elapsed_ms=elapsed_ms,
        input_tokens=getattr(usage, "input_tokens", None),
        output_tokens=getattr(usage, "output_tokens", None),
        total_tokens=getattr(usage, "total_tokens", None),
        cached_input_tokens=getattr(details, "cached_tokens", None),
        status=response.status,
        incomplete_reason=getattr(getattr(response, "incomplete_details", None), "reason", None),
        service_tier=getattr(response, "service_tier", None),
    )


def generate_text(prompt: str, *, max_output_tokens: int = 256) -> str:
    result = generate_response(prompt, max_output_tokens=max_output_tokens)
    if result.status != "completed":
        raise OpenAIServiceError("OpenAI response was not completed.")
    return result.text
