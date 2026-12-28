"""Seed a separately marked PostgreSQL database. Never imports expected labels into RAG."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.config import get_database_url
from app.desk_models import Analysis, AuditEvent, DeskSettings, KnowledgeDocument, Team, TicketWork
from app.desk_schemas import DocumentInput, SettingsInput, TeamInput
from app.models import TicketRecord
from app.schemas import TicketCreate
from app.services.desk_support import index_document

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "demo" / "catalog.json"
EXPECTED = ROOT / "demo" / "expected.json"
MARKER = "ResolveAI synthetic demo database; managed by scripts.seed_demo v1"


def demo_url(source_url, database="resolveai_demo"):
    if not re.fullmatch(r"resolveai_demo(?:_[a-z0-9_]{1,40})?", database):
        raise ValueError("Demo database must be resolveai_demo or resolveai_demo_<suffix>.")
    if source_url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Demo setup requires the existing local PostgreSQL instance.")
    if source_url.database == database:
        raise ValueError("Source and demo database must differ. Use the regular DATABASE_URL.")
    return source_url.set(database=database)


def load_dataset(catalog_path=CATALOG, expected_path=EXPECTED):
    catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
    expected = json.loads(Path(expected_path).read_text(encoding="utf-8"))
    if not catalog.get("synthetic") or not expected.get("synthetic") or catalog["dataset_id"] != expected["dataset_id"]:
        raise ValueError("Dataset must be explicitly synthetic and consistently versioned.")
    groups = (("teams", 6), ("knowledge", 20), ("tickets", 50))
    for group, count in groups:
        records = catalog[group]
        if len(records) != count or len({record["key"] for record in records}) != count:
            raise ValueError("Dataset counts and stable keys must match the specification.")
    team_keys = {row["key"] for row in catalog["teams"]}
    knowledge_keys = {row["key"] for row in catalog["knowledge"]}
    ticket_keys = {row["key"] for row in catalog["tickets"]}
    if len(expected["cases"]) != 50 or {row["ticket_key"] for row in expected["cases"]} != ticket_keys:
        raise ValueError("Each ticket requires exactly one evaluation label.")
    for row in catalog["teams"]:
        TeamInput(name="[DEMO] " + row["name"], description=row["description"])
    for row in catalog["knowledge"]:
        DocumentInput(title=f"[DEMO {row['key']}] {row['title']}", content=row["content"])
    for row in catalog["tickets"]:
        TicketCreate(title=f"[DEMO {row['key']}] {row['title']}", description=row["description"])
        if set(row) != {"key", "title", "description"}:
            raise ValueError("Ticket inputs must not contain evaluation answers.")
    for case in expected["cases"]:
        if (case["team_key"] not in team_keys or case["category"] not in {"access", "network", "hardware", "software", "security", "other"}
                or case["priority"] not in {"low", "medium", "high"} or type(case["requires_human"]) is not bool
                or not set(case["knowledge_keys"]) <= knowledge_keys or not case["rationale"].strip()
                or not set(case.get("acceptable_team_keys", [])) <= team_keys):
            raise ValueError("Invalid evaluation label or reference.")
    fingerprint = sha256(json.dumps([catalog, expected], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return catalog, fingerprint


def ensure_database(source_url, target_url):
    admin_password = os.environ.get("POSTGRES_PASSWORD")
    if not admin_password:
        raise ValueError("Set POSTGRES_PASSWORD in the local .env for the existing Compose PostgreSQL.")
    with psycopg.connect(host=source_url.host, port=source_url.port or 5432, dbname="postgres", user="n8n", password=admin_password, autocommit=True) as connection:
        record = connection.execute("SELECT shobj_description(oid, 'pg_database'), pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s", (target_url.database,)).fetchone()
        if record:
            if record != (MARKER, target_url.username):
                raise ValueError("Existing database is not a managed demo owned by this backend role; refusing changes.")
        else:
            connection.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(target_url.database), sql.Identifier(target_url.username)))
            connection.execute(sql.SQL("COMMENT ON DATABASE {} IS {}").format(sql.Identifier(target_url.database), sql.Literal(MARKER)))


def demo_environment(url):
    # Blank overrides dotenv, so the demo process cannot use the developer's API key.
    inherited={key:value for key,value in os.environ.items() if not key.startswith(('OIDC_','PILOT_BOOTSTRAP','AUTH_SESSION_SECRET'))}
    return dict(inherited, RESOLVEAI_ENV='demo', AUTH_COOKIE_SECURE='false', OPENAI_PAID_ENABLED='false', DATABASE_URL=url.render_as_string(hide_password=False), OPENAI_API_KEY="", OPENAI_MODEL="mock-only-demo",
                AUTOMATION_TOKEN=os.environ.get("DEMO_AUTOMATION_TOKEN", ""))


def populate(engine, catalog, fingerprint, *, anchor=None):
    anchor = anchor or datetime.now(timezone.utc).replace(microsecond=0)
    with Session(engine, expire_on_commit=False) as session, session.begin():
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext('resolveai-demo-seed-v1'))"))
        previous = session.scalar(select(AuditEvent).where(AuditEvent.action == "demo.seeded"))
        if previous:
            manifest = previous.details
            if manifest.get("fingerprint") != fingerprint:
                raise ValueError("Demo has a different dataset version; choose a fresh demo database. No reset performed.")
            for name, model in (("teams", Team), ("knowledge", KnowledgeDocument), ("tickets", TicketRecord)):
                ids = list(manifest[name].values())
                if session.scalar(select(func.count()).select_from(model).where(model.id.in_(ids))) != len(ids):
                    raise ValueError("Demo data was partially deleted; refusing to duplicate or overwrite it.")
            return manifest
        for model in (Team, KnowledgeDocument, TicketRecord, DeskSettings, Analysis, AuditEvent, TicketWork):
            if session.scalar(select(func.count()).select_from(model)):
                raise ValueError("Target demo is nonempty and has no seed marker; refusing to mix data.")
        # Evaluation labels are deliberately not available to the importer.
        settings = SettingsInput(live_enabled=False, auto_route=False, daily_budget_usd=0, request_cap_usd=0,
                                 baseline_minutes=20, hourly_cost_usd=30)
        settings.system_prompt = "ŚRODOWISKO DEMO — wyłącznie fikcyjne dane Orion Works. " + settings.system_prompt
        session.add(DeskSettings(id=1, revision=1, values=settings.model_dump()))
        manifest = dict(dataset_id=catalog["dataset_id"], synthetic=True, fingerprint=fingerprint,
                        as_of=anchor.isoformat(), database=engine.url.database, teams={}, knowledge={}, tickets={},
                        notice="DEMO: fikcyjne czasy, ewidencja i KPI. Wzorcowe klasyfikacje tylko w demo/expected.json.")
        for item in catalog["teams"]:
            row = Team(name="[DEMO] " + item["name"], description="DEMO — fikcyjny zespół. " + item["description"], active=True)
            session.add(row); session.flush(); manifest["teams"][item["key"]] = row.id
        for item in catalog["knowledge"]:
            row = KnowledgeDocument(title=f"[DEMO {item['key']}] {item['title']}", content=item["content"], active=True, version=1, updated_at=anchor - timedelta(days=14))
            session.add(row); index_document(session, row); manifest["knowledge"][item["key"]] = row.id
        # Simulated workflow assignments are editorial queue fixtures, independent of expected.json.
        queue_teams = ["iam"] * 9 + ["network"] * 9 + ["workplace"] * 9 + ["apps"] * 4 + ["workplace"] * 4 + ["apps"] * 2 + ["soc"] * 8 + ["l1"] * 4 + ["iam"]
        high_impact = {"T004", "T008", "T009", "T011", "T014", "T016", "T020", "T027", "T028", "T031", "T036", "T038", "T040", "T041", "T042", "T043", "T044"}
        planned = {"T005", "T013", "T018", "T024", "T025", "T026", "T033", "T034", "T047", "T048"}
        for index, item in enumerate(catalog["tickets"]):
            stage = index % 5
            status = "resolved" if stage == 0 else "in_progress" if stage in (1, 2) else "new"
            created = anchor - timedelta(hours=4 + ((index * 17) % 160))
            updated = created + timedelta(minutes=45 + index * 3) if status != "new" else created
            row = TicketRecord(title=f"[DEMO {item['key']}] {item['title']}",
                description="[DEMO — dane fikcyjne]\n" + item["description"],
                status=status, priority="high" if item["key"] in high_impact else "low" if item["key"] in planned else "medium", created_at=created, updated_at=updated,
                resolved_at=updated if status == "resolved" else None, revision=1)
            session.add(row); session.flush(); manifest["tickets"][item["key"]] = row.id
            escalated = status != "resolved" and index in {3, 10, 13, 15, 26, 30, 37, 39, 40, 41, 42, 43}
            category = "access" if index < 9 or index == 49 else "network" if index < 18 else "hardware" if index < 27 else "software" if index < 37 else "security" if index < 45 else "other"
            session.add(TicketWork(ticket_id=row.id, team_id=manifest["teams"][queue_teams[index]] if status != "new" else None,
                category=category if status != "new" else "other", categories=[category if status != "new" else "other"], supporting_team_ids=[], escalated=escalated,
                escalation_reason="[DEMO] Symulowana eskalacja do konsultanta; brak wykonanych działań." if escalated else "",
                handling_minutes=float(6 + index % 16) if status == "resolved" else float(index % 7) if status == "in_progress" else 0))
            session.add(AuditEvent(ticket_id=row.id, action="demo.ticket_loaded", actor="demo-seeder",
                details=dict(synthetic=True, ticket_key=item["key"], simulated_status=status, expected_labels_imported=False), created_at=updated))
        session.add(AuditEvent(action="demo.seeded", actor="demo-seeder", details=manifest, created_at=anchor))
        return manifest


def prepare_demo(source_url, database="resolveai_demo", *, manifest_path=None):
    target_url = demo_url(source_url, database)
    catalog, fingerprint = load_dataset()
    ensure_database(source_url, target_url)
    migrated = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=demo_environment(target_url), capture_output=True, timeout=90)
    if migrated.returncode:
        raise RuntimeError("Demo migration failed. Credentials and connection details were not printed.")
    engine = create_engine(target_url, pool_pre_ping=True)
    try:
        manifest = populate(engine, catalog, fingerprint)
    finally:
        engine.dispose()
    path = Path(manifest_path) if manifest_path else ROOT / "demo" / "runtime" / f"{database}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return target_url, manifest


def main():
    parser = argparse.ArgumentParser(description="Create an isolated, free ResolveAI demonstration database.")
    parser.add_argument("--database", default="resolveai_demo")
    args = parser.parse_args()
    try:
        url, manifest = prepare_demo(get_database_url(), args.database)
    except (ValueError, RuntimeError) as error:
        print(f"Demo setup stopped: {error}", file=sys.stderr); return 1
    except Exception:
        print("Demo setup stopped: database unavailable or setup failed. No credentials printed.", file=sys.stderr); return 1
    print(f"DEMO ready: {url.database}; {len(manifest['teams'])} teams, {len(manifest['knowledge'])} articles, {len(manifest['tickets'])} tickets. No API calls.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
