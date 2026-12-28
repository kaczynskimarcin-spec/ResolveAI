"""Start ResolveAI locally with sample data: database, instructions and automation in one command."""
import argparse
import os
import socket
import subprocess
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import get_database_url
from app.desk_models import AuditEvent
from app.desk_schemas import SettingsInput
from app.services.desk_support import audit, settings_record
from app.services.openai_pricing import RATES, estimate_cost_usd
from scripts.seed_demo import DATABASE, ROOT, demo_environment, prepare_demo


def prepare_showcase(url):
    """First start only: employee instructions, automation and SLA. Later settings stay as the user left them."""
    from scripts.prepare_itsm_demo import prepare
    engine = create_engine(url)
    try:
        with Session(engine) as session:
            ready = session.scalar(select(AuditEvent.id).where(AuditEvent.action == "demo.itsm_prepared"))
        if ready is None: prepare(engine)
    finally: engine.dispose()


def openai_configuration():
    """Key and model from .env, checked before anything starts. No request is sent and the key is never printed."""
    key, model = ((os.environ.get(name) or "").strip() for name in ("OPENAI_API_KEY", "OPENAI_MODEL"))
    if not key or not model:
        raise ValueError("Tryb --ai wymaga OPENAI_API_KEY i OPENAI_MODEL w pliku .env.")
    if estimate_cost_usd(model, 1, 1, 0) is None:
        raise ValueError("Nieznana cena modelu z OPENAI_MODEL. Obsługiwane: " + ", ".join(RATES) + ".")
    return key, model


def select_mode(url, ai):
    """Switch new tickets between OpenAI and local rules. Settings change only when the mode does."""
    engine = create_engine(url)
    try:
        with Session(engine) as session:
            row = settings_record(session, lock=True)
            values = SettingsInput.model_validate(row.values).model_dump()
            if values["live_enabled"] != ai:
                values.update(live_enabled=ai, portal_live_enabled=ai, automation_mock=not ai,
                              daily_budget_usd=1 if ai else 0, request_cap_usd=.03 if ai else 0)
                row.values = values; row.revision += 1
                audit(session, "settings.updated", revision=row.revision, ai=ai)
            session.commit()
    finally: engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="Run ResolveAI locally. Without --ai no API key is passed to the child process.")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--database", default=DATABASE)
    parser.add_argument("--ai", action="store_true", help="use OpenAI for new tickets (paid; key and model from .env)")
    args = parser.parse_args()
    if args.port == 8000 or not 1024 <= args.port <= 65535:
        parser.error("Use a separate unprivileged port (default: 8001), never 8000.")
    try:
        source = get_database_url()  # Loads .env before the key is read.
        ai = openai_configuration() if args.ai else None
    except (RuntimeError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2
    try:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", args.port))
        url, _ = prepare_demo(source, args.database)
        prepare_showcase(url)
        select_mode(url, ai is not None)
    except Exception:
        print("Startup stopped: port unavailable or data could not be prepared. No credentials printed.", file=sys.stderr)
        return 1
    print(f"ResolveAI: http://127.0.0.1:{args.port}/desk (IT), http://127.0.0.1:{args.port}/portal (pracownik)", flush=True)
    print("Analiza: " + (f"OpenAI ({ai[1]}), płatna, z budżetem dziennym" if ai else "reguły lokalne, bez opłat"), flush=True)
    return subprocess.call([sys.executable, "-m", "uvicorn", "scripts.demo_app:app", "--host", "127.0.0.1", "--port", str(args.port)],
                           cwd=ROOT, env=dict(demo_environment(url, ai), RESOLVEAI_WORKER="true"))


if __name__ == "__main__":
    raise SystemExit(main())
