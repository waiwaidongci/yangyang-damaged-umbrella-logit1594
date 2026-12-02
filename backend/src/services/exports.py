import csv
import io

from src.database import pool
from src.domain import handoff, measurement
from src.domain.contract import RESOURCE
from src.enums import Verdict
from src.errors import Problem
from src.models import measurements as sheets, reviews, runs, workbench


def publication(run_id):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        review = reviews.retrieve(conn, run_id)
    if review is None or review["verdict"] != Verdict.APPROVE:
        raise Problem(409, "release_not_approved", "Publication requires reviewer approval.")
    return {
        "release_id": run_id,
        "resource": RESOURCE,
        "dataset_id": run["dataset_id"],
        "dataset_sha256": run["report"]["dataset_sha256"],
        "handoff": run["report"]["handoff"],
        "artifact": run["report"]["artifact"],
        "review": review,
    }


def render_csv(release):
    artifact = release["artifact"]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=artifact["columns"])
    writer.writeheader()
    for row in artifact["records"]:
        # Untrusted sample IDs and categories must not become spreadsheet formulas.
        safe = {
            key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
            for key, value in row.items()
        }
        writer.writerow(safe)
    return buffer.getvalue()


def allocation(run_id, capacity):
    released = publication(run_id)
    with pool.connection() as conn:
        records, claimed_ids = reconciled_records(conn, run_id, released["artifact"]["records"])
    plan = handoff.plan(records, capacity, claimed_ids)
    return {
        **plan,
        "capacity": capacity,
        "release_id": released["release_id"],
        "dataset_sha256": released["dataset_sha256"],
        "action": released["handoff"]["action"],
    }


def reconciled_records(conn, run_id, records):
    """Overlay the multi-sheet state onto the released intake records."""
    if sheets.sheet_by_name(conn, run_id, "intake") is None:
        return records, []
    grouped = sheets.readings_by_umbrella(conn, run_id)
    states = {row["umbrella_id"]: row for row in workbench.states(conn, run_id)}
    claimed = [umbrella_id for umbrella_id, state in states.items()
               if state["status"] == measurement.CLAIMED]
    merged = []
    for record in records:
        state = states.get(record["id"])
        if state is None:
            merged.append(record)
            continue
        if state["status"] == measurement.CLAIMED:
            continue
        readings = grouped.get(record["id"], [])
        sheet_scores = [{"sheet": row["sheet"], "donor_probability": row["donor_probability"],
                         "recommendation": row["recommendation"]}
                        for row in readings]
        if state["status"] == measurement.AWAITING_REMEASURE:
            merged.append({
                **record, "recommendation": measurement.MEASURE_AGAIN,
                "review": True, "awaiting_remeasure": True, "sheet_scores": sheet_scores,
            })
            continue
        probabilities = [row["donor_probability"] for row in readings
                         if row["recommendation"] == state["resolution"]]
        merged.append({
            **record, "recommendation": state["resolution"],
            "donor_probability": max(probabilities) if probabilities else record["donor_probability"],
            "review": False, "awaiting_remeasure": False, "sheet_scores": sheet_scores,
        })
    return merged, claimed
