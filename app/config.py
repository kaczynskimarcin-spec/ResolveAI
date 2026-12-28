import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url

ROOT = Path(__file__).resolve().parents[1]


def environment() -> str:
    value = os.getenv("RESOLVEAI_ENV", "pilot")
    if value not in {"pilot", "demo", "test"}:
        raise RuntimeError("Invalid RESOLVEAI_ENV. Use the dedicated pilot or demo launcher.")
    return value


def paid_enabled() -> bool:
    return environment() != "pilot" or os.getenv("OPENAI_PAID_ENABLED", "false").lower() == "true"


def ai_enabled() -> bool:
    """Local start with --ai: the owner chose OpenAI for new tickets. Budgets still apply."""
    return environment() != "pilot" and os.getenv("RESOLVEAI_AI", "false").lower() == "true"


def require_paid_approval():
    from fastapi import HTTPException
    if not paid_enabled():
        raise HTTPException(403, "Płatne AI nie zostało zatwierdzone dla pilota. Zgłoszenie wymaga obsługi konsultanta.")


def get_database_url() -> URL:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    value = os.getenv("DATABASE_URL")
    if not value:
        raise RuntimeError("Set DATABASE_URL in .env or the environment.")
    url = make_url(value)
    if url.drivername != "postgresql+psycopg":
        raise ValueError("DATABASE_URL must use postgresql+psycopg (psycopg 3).")
    return url
