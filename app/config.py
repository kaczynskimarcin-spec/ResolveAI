import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url


def get_database_url() -> URL:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    value = os.getenv("DATABASE_URL")
    if not value:
        raise RuntimeError("Set DATABASE_URL in .env or the environment.")
    url = make_url(value)
    if url.drivername != "postgresql+psycopg":
        raise ValueError("DATABASE_URL must use postgresql+psycopg (psycopg 3).")
    return url
