from contextlib import asynccontextmanager
import logging

from typing import Annotated

from fastapi import Depends, FastAPI, Query

from src.cache import client
from src.config import settings
from src.database import migrate, pool
from src.domain import contract, decision
from src.enums import Role
from src.errors import configure_errors
from src.middleware import limit_body, request_context
from src.models import audit
from src.routes import auth, datasets, measurements, reviews, runs
from src.security import require


@asynccontextmanager
async def lifespan(_app):
    settings.validate()
    pool.open(wait=True)
    try:
        migrate()
        if settings.seed_demo:
            from scripts.seed_demo import seed
            try:
                seed()
            except Exception:
                logging.getLogger(__name__).exception("Demo seed failed")
        yield
    finally:
        client.close()
        pool.close()


app = FastAPI(title=contract.TITLE, description=contract.WORKFLOW, version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)
configure_errors(app)
app.middleware("http")(limit_body)
app.middleware("http")(request_context)
for router in (auth.router, datasets.router, runs.router, reviews.router,
               measurements.sheets_router, measurements.workbench_router):
    app.include_router(router, prefix="/api")


@app.get("/healthz", tags=["Operations"])
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1").fetchone()
    client.ping()
    return {"status": "healthy", "project": contract.SLUG, "postgres": "ready", "redis": "ready"}


@app.get("/api/workflow", tags=["Operations"])
def workflow():
    return {
        "project": contract.SLUG, "title": contract.TITLE, "method": contract.METHOD,
        "team": contract.TEAM, "workflow": contract.WORKFLOW, "downstream": contract.DOWNSTREAM,
        "resource": f"/api/{contract.RESOURCE}", "sample_file": contract.SAMPLE_FILE,
        "observation": contract.Observation.model_json_schema(),
        "parameters": contract.Parameters.model_json_schema(),
        "handoff_rule": decision.RULE, "handoff_route": "/api/runs/{run_id}/release/donor-bench-dispatch",
        "measurement": {
            "intake_sheet": "intake",
            "supplement_route": "/api/runs/{run_id}/supplements",
            "recheck_route": "/api/runs/{run_id}/rechecks",
            "claim_route": "/api/runs/{run_id}/claims",
            "claim_readback_route": "/api/runs/{run_id}/claims/{claim_id}",
            "umbrella_route": "/api/runs/{run_id}/umbrellas",
            "rule": {
                "one_fit": "Every sheet reading is scored by the run's single fitted model.",
                "handoff": "Sheets that all agree on keep-for-repair or parts-donor keep the normal handoff.",
                "recheck": "Disagreeing sheets await a workbench re-measure over the readings booked then.",
                "late_supplement": "A later disagreeing supplement re-queues an unclaimed umbrella for re-measure "
                                   "and flags a claimed umbrella for follow-up on its original claim order.",
                "claim_point_in_time": "A claim judges from the readings already booked when it is submitted.",
                "retry": "Repeating the same supplement does not book a reading twice.",
            },
            "near_threshold": 0.12,
        },
    }


@app.get("/api/audit", tags=["Operations"])
def recent_audit(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    _user=Depends(require(Role.REVIEWER)),
):
    with pool.connection() as conn:
        return audit.recent(conn, limit)
