"""Demo entry point. Operational AI stays mock; manual benchmark has a separate opt-in."""
import json
import os
import re

from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import text

from app.config import get_database_url
from scripts.seed_demo import MARKER

url = get_database_url()
if not re.fullmatch(r"resolveai_demo(?:_[a-z0-9_]{1,40})?", url.database or "") or url.host not in {"localhost", "127.0.0.1", "::1"}:
    raise RuntimeError("Demo requires a separate local resolveai_demo database. Start with python -m scripts.run_demo.")
os.environ["OPENAI_API_KEY"] = ""
os.environ["OPENAI_MODEL"] = "mock-only-demo"
os.environ["AUTOMATION_TOKEN"] = os.environ.get("DEMO_AUTOMATION_TOKEN", "")

from app.main import app
from app.database import engine

with engine.connect() as connection:
    marker = connection.scalar(text("SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = current_database()"))
    seeded = connection.scalar(text("SELECT count(*) FROM desk_audit WHERE action = 'demo.seeded'")) if marker == MARKER else 0
if marker != MARKER or seeded != 1:
    raise RuntimeError("Database is not an initialized ResolveAI demo. Run python -m scripts.seed_demo first.")

BANNER = ('<div class="notice" role="alert"><strong>DEMO · FIKCYJNY SERVICE DESK</strong>'
          '<p>Osobna baza demonstracyjna. Wszystkie zgłoszenia, procedury, czasy i KPI są symulowane '
          'i nie trafiają do rzeczywistych KPI. Obsługa zgłoszeń używa mock. Płatna ewaluacja wymaga osobnego włączenia i ręcznego startu z budżetem.</p></div>')


@app.middleware("http")
async def demo_guard(request, call_next):
    paid_path = request.url.path in {"/playground/generate", "/portal/api/cases"} or re.fullmatch(r"/desk/api/tickets/[0-9]+/analyses/?", request.url.path)
    settings_path = request.url.path.rstrip("/") == "/desk/api/settings"
    if request.method in {"POST", "PUT", "PATCH"} and (paid_path or settings_path):
        content = bytearray()
        async for part in request.stream():
            content.extend(part)
            if len(content) > 262144:
                return JSONResponse({"detail": "Request too large."}, status_code=413)
        request._body = bytes(content)
        try:
            payload = json.loads(content)
        except (ValueError, UnicodeDecodeError):
            return JSONResponse({"detail": "Invalid JSON."}, status_code=422)
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "Expected an object."}, status_code=422)
        unsafe = paid_path and payload.get("mock", True) is not True
        unsafe = unsafe or (settings_path and (payload.get("live_enabled", False) is not False or payload.get("portal_live_enabled", False) is not False
            or payload.get("automation_mock", True) is not True or payload.get("daily_budget_usd", 0) != 0
            or payload.get("request_cap_usd", 0) != 0))
        if unsafe:
            return JSONResponse({"detail": "DEMO: płatne AI jest zablokowane. Automatyzacja może używać wyłącznie mock."}, status_code=403)
    response = await call_next(request)
    if response.status_code == 200 and request.url.path.rstrip("/") == "/desk/api/overview":
        payload = json.loads(b"".join([part async for part in response.body_iterator]))
        payload.update(data_scope="demo", synthetic=True)
        payload["notes"] = "DEMO — wszystkie KPI wyłącznie symulowane, oddzielone od rzeczywistej bazy. " + payload["notes"]
        return JSONResponse(payload, headers={key: value for key, value in response.headers.items() if key.lower() != "content-length"})
    if response.status_code == 200 and request.url.path.rstrip("/") in {"/desk", "/playground", "/portal"}:
        body = b"".join([part async for part in response.body_iterator]).decode("utf-8")
        body = body.replace("<main>", "<main>" + BANNER, 1)
        body = body.replace("<title>", "<title>[DEMO] ", 1)
        return HTMLResponse(body, headers={key: value for key, value in response.headers.items() if key.lower() != "content-length"})
    return response
