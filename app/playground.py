from dataclasses import asdict
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

from app.services.openai_pricing import PRICING_DATE, PRICING_SOURCE, estimate_cost_usd
from app.services.openai_service import (
    GenerationResult, OpenAIConfigurationError, OpenAIServiceError, OpenAIServiceTimeoutError,
    generate_response,
)

ASSETS = Path(__file__).resolve().parent / "static" / "playground"
router = APIRouter(prefix="/playground", tags=["playground"])


class PlaygroundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instructions: str = Field(default="", max_length=10_000)
    ticket: str = Field(min_length=1, max_length=20_000)
    max_output_tokens: StrictInt = Field(default=256, ge=16, le=4096)
    mock: StrictBool = True

    @field_validator("ticket")
    @classmethod
    def reject_blank_ticket(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Ticket text cannot be blank.")
        return value


class PlaygroundResponse(BaseModel):
    text: str
    model: str
    elapsed_ms: float
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cached_input_tokens: int | None
    status: str
    incomplete_reason: str | None
    mock: bool
    usage_source: str
    estimated_cost_usd: float | None
    cost_note: str
    pricing_date: str | None
    pricing_source: str | None


@router.get("", include_in_schema=False)
def playground_page() -> FileResponse:
    return FileResponse(ASSETS / "index.html", headers={
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
    })


@router.post("/generate", response_model=PlaygroundResponse)
def playground_generate(payload: PlaygroundRequest, response: Response) -> PlaygroundResponse:
    response.headers["Cache-Control"] = "no-store"
    if payload.mock:
        text = ("Podgląd zapytania - bez odpowiedzi modelu.\n\n" + payload.ticket)[:payload.max_output_tokens * 4]
        input_tokens = (len(payload.instructions) + len(payload.ticket) + 3) // 4
        output_tokens = (len(text) + 3) // 4
        result = GenerationResult(text, "lokalny - bez wywołania API", 0.0, input_tokens,
                                  output_tokens, input_tokens + output_tokens, 0, "completed")
        return PlaygroundResponse(**asdict(result), mock=True, usage_source="simulated",
                                  estimated_cost_usd=0.0, cost_note="Tryb lokalny jest bezpłatny. Tokeny są szacowane.",
                                  pricing_date=None, pricing_source=None)
    try:
        result = generate_response(payload.ticket, instructions=payload.instructions,
                                   max_output_tokens=payload.max_output_tokens)
    except OpenAIConfigurationError:
        raise HTTPException(503, "Brak konfiguracji OpenAI na serwerze.") from None
    except OpenAIServiceTimeoutError:
        raise HTTPException(504, "Przekroczono czas oczekiwania na OpenAI. Zapytanie nie zostało ponowione.") from None
    except OpenAIServiceError:
        raise HTTPException(502, "Zapytanie do OpenAI nie powiodło się. Sprawdź konfigurację i limity API.") from None
    cost = estimate_cost_usd(result.model, result.input_tokens, result.output_tokens, result.cached_input_tokens)
    note = "Szacunek USD według standardowych stawek tekstowych, bez podatków i indywidualnych rabatów."
    if cost is None:
        note = "Brak wyceny: nieznana stawka modelu lub API nie zwróciło zużycia tokenów."
    return PlaygroundResponse(**asdict(result), mock=False, usage_source="api",
                              estimated_cost_usd=cost, cost_note=note,
                              pricing_date=PRICING_DATE, pricing_source=PRICING_SOURCE)
