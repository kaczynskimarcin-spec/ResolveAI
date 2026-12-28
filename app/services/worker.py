"""Optional in-process automation: the same leased queue as n8n, without an extra service.

It only calls the guarded steps of app.services.automation, so budgets, safety rules and
"never repeat a paid call" apply unchanged. n8n and this worker may run side by side.
"""
import asyncio
import logging
import os

from fastapi import HTTPException

INTERVAL_SECONDS = 5
log = logging.getLogger("resolveai.worker")


def enabled():
    return os.getenv("RESOLVEAI_WORKER", "false").lower() == "true"


def run_once(session_factory):
    """SLA monitoring, recovery of interrupted cases and one queued ticket. Returns processed tickets."""
    from app.services import automation
    with session_factory() as session:
        jobs = automation.claim(session)
    for job in jobs:
        try:
            with session_factory() as session:
                result = automation.analyze(session, job["id"], job["lease_token"])
            if result["disposition"] != "finished":
                with session_factory() as session:
                    automation.finish(session, job["id"], job["lease_token"], "route" if result["disposition"] == "route" else "escalate")
        except HTTPException as error:
            # Changed meanwhile or taken over: the lease expires and the next claim decides again.
            log.info("Automation job postponed (HTTP %s)", error.status_code)
    return len(jobs)


async def run_forever(session_factory):
    while True:
        try:
            while await asyncio.to_thread(run_once, session_factory): pass
        except Exception as error:
            # Never print SQL, ticket content or connection details.
            log.warning("Automation paused after %s; next attempt shortly", type(error).__name__)
        await asyncio.sleep(INTERVAL_SECONDS)
