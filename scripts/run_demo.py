"""Launch the existing app against its isolated synthetic database on loopback."""
import argparse
import socket
import subprocess
import sys

from app.config import get_database_url
from scripts.seed_demo import ROOT, demo_environment, prepare_demo


def main():
    parser = argparse.ArgumentParser(description="Run ResolveAI DEMO. No real API key is passed to the child process.")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--database", default="resolveai_demo")
    args = parser.parse_args()
    if args.port == 8000 or not 1024 <= args.port <= 65535:
        parser.error("Use a separate unprivileged port (default: 8001), never 8000.")
    try:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", args.port))
        url, _ = prepare_demo(get_database_url(), args.database)
    except Exception:
        print("Demo startup stopped: port unavailable or dataset could not be prepared. No credentials printed.", file=sys.stderr)
        return 1
    print(f"DEMO ONLY: http://127.0.0.1:{args.port}/desk — synthetic data and KPI, paid OpenAI blocked.", flush=True)
    return subprocess.call([sys.executable, "-m", "uvicorn", "scripts.demo_app:app", "--host", "127.0.0.1", "--port", str(args.port)],
                           cwd=ROOT, env=demo_environment(url))


if __name__ == "__main__":
    raise SystemExit(main())
