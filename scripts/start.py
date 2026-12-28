"""Start ResolveAI locally with sample data: database, instructions and automation in one command."""
import argparse
import socket
import subprocess
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import get_database_url
from app.desk_models import AuditEvent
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


def main():
    parser = argparse.ArgumentParser(description="Run ResolveAI locally. No API key is passed to the child process.")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--database", default=DATABASE)
    args = parser.parse_args()
    if args.port == 8000 or not 1024 <= args.port <= 65535:
        parser.error("Use a separate unprivileged port (default: 8001), never 8000.")
    try:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", args.port))
        url, _ = prepare_demo(get_database_url(), args.database)
        prepare_showcase(url)
    except Exception:
        print("Startup stopped: port unavailable or data could not be prepared. No credentials printed.", file=sys.stderr)
        return 1
    print(f"ResolveAI: http://127.0.0.1:{args.port}/desk (IT), http://127.0.0.1:{args.port}/portal (pracownik)", flush=True)
    return subprocess.call([sys.executable, "-m", "uvicorn", "scripts.demo_app:app", "--host", "127.0.0.1", "--port", str(args.port)],
                           cwd=ROOT, env=dict(demo_environment(url), RESOLVEAI_WORKER="true"))


if __name__ == "__main__":
    raise SystemExit(main())
