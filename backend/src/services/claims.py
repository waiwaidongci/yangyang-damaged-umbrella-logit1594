"""Claim orders for umbrellas that the workbench has taken away."""
from psycopg.errors import UniqueViolation

from src.database import pool
from src.domain import measurement
from src.errors import Problem
from src.models import audit, measurements as store, workbench
from src.schemas.measurements import ClaimInput
from src.services.measurements import (
    canonical, ensure_baseline, intake_roster, reading_summary, ready_run, umbrella_status,
)


def claim(run_id, actor_id, data, key):
    ids = data.umbrella_ids
    if len(set(ids)) != len(ids):
        raise Problem(422, "duplicate_umbrella", "Umbrella IDs must be unique within one claim order.")
    checksum = canonical({"umbrella_ids": sorted(ids)})

    with pool.connection() as conn:
        run = ready_run(conn, run_id)
        ensure_baseline(conn, run)

        existing_by_key = workbench.order_by_key(conn, run_id, actor_id, key)
        if existing_by_key is not None:
            if existing_by_key["checksum"] != checksum:
                raise Problem(409, "request_key_conflict", "Use a different idempotency key for this claim.")
            return readback(conn, run_id, existing_by_key["id"])

        roster = intake_roster(conn, run_id)
        unknown = sorted(set(ids) - set(roster))
        if unknown:
            raise Problem(422, "umbrella_not_in_batch",
                          f"Not a pending umbrella of this batch: {', '.join(unknown[:5])}.")

        locks = {}
        for umbrella_id in sorted(ids):
            locks[umbrella_id] = workbench.lock_state(conn, run_id, umbrella_id)

        # A concurrent retry may have committed the same key while we waited for the lock.
        raced = workbench.order_by_key(conn, run_id, actor_id, key)
        if raced is not None:
            if raced["checksum"] != checksum:
                raise Problem(409, "request_key_conflict", "Use a different idempotency key for this claim.")
            return readback(conn, run_id, raced["id"])

        for umbrella_id in sorted(ids):
            state = locks[umbrella_id]
            if state["status"] == measurement.CLAIMED:
                raise Problem(409, "already_claimed", "Umbrella is already on a claim order.")
            if state["status"] == measurement.AWAITING_REMEASURE:
                raise Problem(409, "awaiting_remeasure",
                              "Conflicting readings must be re-measured before claiming.")

        try:
            with conn.transaction():
                order, _created = workbench.create_order(conn, run_id, actor_id, key, checksum)
        except UniqueViolation:
            raced = workbench.order_by_key(conn, run_id, actor_id, key)
            if raced is None or raced["checksum"] != checksum:
                raise Problem(409, "request_key_conflict",
                              "Use a different idempotency key for this claim.") from None
            return readback(conn, run_id, raced["id"])
        if order is None:
            raise Problem(409, "request_key_conflict", "Use a different idempotency key for this claim.")

        for umbrella_id in sorted(ids):
            state = locks[umbrella_id]
            snapshot = [reading_summary(row) for row in store.readings_for(conn, run_id, umbrella_id)]
            item, created = workbench.create_item(
                conn, order["id"], run_id, umbrella_id, state["resolution"], snapshot,
            )
            if not created:
                raise Problem(409, "already_claimed", "Umbrella is already on a claim order.")
            workbench.update_state(conn, run_id, umbrella_id, measurement.CLAIMED,
                                   state["resolution"], measurement.CLAIM_BASIS)
        audit.record(conn, actor_id, "claim.created", run_id,
                     {"order_id": str(order["id"]), "umbrellas": len(ids)})
        return readback(conn, run_id, order["id"])


def readback(conn, run_id, order_id):
    order = workbench.order(conn, run_id, order_id)
    if order is None:
        raise Problem(404, "claim_missing", "Claim order was not found.")
    items = []
    for item in workbench.items(conn, order_id):
        follow_ups = workbench.follow_ups(conn, item["id"])
        items.append({
            "umbrella_id": item["umbrella_id"],
            "status": item["status"],
            "disposition": item["disposition"],
            "scores": item["reading_snapshot"],
            "follow_ups": [
                {"measurement_id": row["measurement_id"], "reason": row["reason"],
                 "details": row["details"], "created_at": row["created_at"]}
                for row in follow_ups
            ],
            "umbrella": umbrella_status(conn, run_id, item["umbrella_id"]),
        })
    return {
        "claim_id": order["id"], "run_id": order["run_id"],
        "submitted_by": order["submitted_by_name"], "created_at": order["created_at"],
        "items": items,
    }


def claim_detail(run_id, order_id):
    with pool.connection() as conn:
        ready_run(conn, run_id)
        return readback(conn, run_id, order_id)


def claim_orders(run_id):
    with pool.connection() as conn:
        ready_run(conn, run_id)
        return [
            {"claim_id": row["id"], "submitted_by": row["submitted_by_name"],
             "created_at": row["created_at"],
             "umbrellas": [item["umbrella_id"] for item in workbench.items(conn, row["id"])]}
            for row in workbench.orders(conn, run_id)
        ]
