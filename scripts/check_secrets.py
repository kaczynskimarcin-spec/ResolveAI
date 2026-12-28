"""Fail closed before committing local environment files or API credentials."""

import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys

OPENAI_KEY = re.compile(rb"\bsk-[A-Za-z0-9_-]{20,}\b")
SECRET_NAMES = ("OPENAI_API_KEY", "AUTOMATION_TOKEN", "DEMO_AUTOMATION_TOKEN", "AUTH_SESSION_SECRET",
                "OIDC_CLIENT_SECRET", "PILOT_BOOTSTRAP_PASSWORD", "DATABASE_URL", "MIGRATION_DATABASE_URL", "POSTGRES_PASSWORD", "N8N_ENCRYPTION_KEY")


def is_env_file(name: str) -> bool:
    filename = PurePosixPath(name).name
    return filename != ".env.example" and (filename == ".env" or filename.startswith(".env."))


def local_keys(root: Path) -> set[bytes]:
    values = {os.getenv(name, "").strip() for name in SECRET_NAMES}
    for path in root.glob('.env*'):
        if not path.is_file() or path.name=='.env.example':continue
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.match(r"\s*(?:export\s+)?(?:" + "|".join(SECRET_NAMES) + r")\s*=\s*(.*)", line)
            if match:
                try:
                    parts = shlex.split(match[1], comments=True)
                except ValueError:
                    raise ValueError("Invalid local API key assignment.") from None
                if parts:
                    values.add(parts[0])
    from urllib.parse import urlsplit,unquote
    for value in tuple(values):
        if value.startswith('postgresql'):
            password=urlsplit(value).password
            if password:values.add(unquote(password))
    return {value.encode("utf-8") for value in values if len(value) >= 8}


def git(*arguments: str) -> bytes:
    return subprocess.run(["git", *arguments], check=True, capture_output=True).stdout


def main() -> int:
    try:
        root = Path(os.fsdecode(git("rev-parse", "--show-toplevel").strip()))
        keys = local_keys(root)
        names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
        for encoded_name in names.split(b"\0"):
            if not encoded_name:
                continue
            name = os.fsdecode(encoded_name)
            if is_env_file(name):
                print("Commit blocked: a protected environment file is staged.", file=sys.stderr)
                return 1
            if name.startswith(('var/','backups/')) or PurePosixPath(name).suffix in {'.dump','.backup'}:
                print('Commit blocked: private operational data is staged.',file=sys.stderr)
                return 1
            data = git("show", ":" + name)
            if OPENAI_KEY.search(data) or any(key in data for key in keys):
                print("Commit blocked: an API credential was detected in staged content.", file=sys.stderr)
                return 1
    except (OSError, ValueError, subprocess.CalledProcessError):
        print("Commit blocked: secret validation could not be completed.", file=sys.stderr)
        return 2
    print("Secret guard: staged files passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
