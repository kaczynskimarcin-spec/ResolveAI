"""Capability authentication restricted to n8n job endpoints."""
import hmac
import os
from pathlib import Path

from dotenv import dotenv_values
from fastapi import HTTPException, Request


def automation_authorized(request: Request) -> bool:
    settings = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
    expected = os.environ.get("AUTOMATION_TOKEN", settings.get("AUTOMATION_TOKEN")) or ""
    supplied = request.headers.get("X-ResolveAI-Token", "")
    return len(expected) >= 32 and hmac.compare_digest(supplied.encode(), expected.encode())


def require_automation(request: Request):
    if not automation_authorized(request):
        raise HTTPException(401, "Invalid automation credential")
