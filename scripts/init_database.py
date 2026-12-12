"""Create the backend database and role in the existing local Compose PostgreSQL."""

import os

import psycopg
from psycopg import sql

from app.config import get_database_url


def main() -> None:
    url = get_database_url()
    if not all((url.username, url.password, url.database)):
        raise ValueError("DATABASE_URL must include a username, password and database.")
    with psycopg.connect(
        host=url.host,
        port=url.port or 5432,
        dbname="postgres",
        user="n8n",
        password=os.environ["POSTGRES_PASSWORD"],
        autocommit=True,
    ) as connection:
        if not connection.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (url.username,)
        ).fetchone():
            connection.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(url.username), sql.Literal(url.password)
                )
            )
        if not connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (url.database,)
        ).fetchone():
            connection.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(url.database), sql.Identifier(url.username)
                )
            )
    with psycopg.connect(
        host=url.host,
        port=url.port or 5432,
        dbname=url.database,
        user=url.username,
        password=url.password,
    ) as connection:
        connection.execute("SELECT 1")
    print("Backend database and login ready. Run: python -m alembic upgrade head")


if __name__ == "__main__":
    main()
