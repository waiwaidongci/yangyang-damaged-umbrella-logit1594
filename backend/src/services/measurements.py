"""Book supplementary measurement sheets and adjudicate workbench re-checks."""
import hashlib
import json
from uuid import uuid4

from psycopg.errors import UniqueViolation

from src.database import pool
from src.domain import algorithm, measurement
from src.errors import Problem
from src.models import audit, datasets, measurements as store, runs, workbench
from src.schemas.measurements import merged_reading, reading_values


def canonical(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(),
    ).hexdigest()


def ready_run(conn, run_id):
    run = runs.retrieve(conn, run_id)
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    if run["state"] != "succeeded" or run["report"] is None:
        raise Problem(409, "run_not_complete", "Measurement sheets require a successful run.")
    return run


def model_for(conn, run):
    report = run["report"]
    model = report.get("model")
    if model is not None:
        return model, report["diagnostics"]["threshold"]
    dataset = datasets.retrieve(conn, run["dataset_id"])
    history = [row for row in dataset["rows"] if row["observed"]]
    return algorithm.fitted(history), report["diagnostics"]["threshold"]


def intake_roster(conn, run_id):
    return {row["umbrella_id"]: row for row in store.intake_readings(conn, run_id)}


def install_baseline(conn, run_id, dataset, report):
    """Record the intake sheet for the pending umbrellas of a finished run."""
    if report["diagnostics"]["release_source"] != "pending":
        return
    sheet, _created = store.create_sheet(
        conn, run_id, "intake", "intake", report["dataset_sha256"], None, None,
    )
    pending = {row["id"]: row for row in dataset["rows"] if not row["observed"]}
    states = []
    for record in report["artifact"]["records"]:
        row = pending.get(record["id"])
        if row is None:
            continue
        reading = {"id": record["id"], **reading_values_from_row(row)}
        _stored, created = store.insert_reading(
            conn, run_id, sheet["id"], record["id"], reading,
            record["donor_probability"], record["recommendation"],
        )
        if created:
            status, resolution, basis = measurement.initial_state([record])
            states.append((record["id"], status, resolution, basis))
    workbench.create_states(conn, run_id, states)


def reading_values_from_row(row):
    return {
        key: row[key]
        for key in ("frame_family", "broken_ribs", "matching_spares", "latch_fit_pct",
                    "hinge_slack_mm", "matched_requests", "salvage_parts")
    }


def ensure_baseline(conn, run):
    """Backfill the intake sheet for runs finished before this feature existed."""
    if store.sheet_by_name(conn, run["id"], "intake") is not None:
        return
    dataset = datasets.retrieve(conn, run["dataset_id"])
    install_baseline(conn, run["id"], dataset, run["report"])


def reading_summary(row):
    summary = {
        "reading_id": str(row["id"]),
        "umbrella_id": row["umbrella_id"],
        "sheet": row["sheet"],
        "kind": row["kind"],
        "donor_probability": row["donor_probability"],
        "recommendation": row["recommendation"],
        "settled": row.get("settled_at") is not None,
        "booked_at": row["created_at"].isoformat(),
    }
    return summary


def umbrella_status(conn, run_id, umbrella_id):
    row = workbench.state(conn, run_id, umbrella_id)
    return {
        "umbrella_id": umbrella_id,
        "status": row["status"],
        "resolution": row["resolution"],
        "resolution_basis": row["resolution_basis"],
    }


def supplement(run_id, actor_id, data, key):
    ids = [reading.id for reading in data.readings]
    if len(set(ids)) != len(ids):
        raise Problem(422, "duplicate_umbrella", "Umbrella IDs must be unique within one supplement.")
    payload = data.model_dump(exclude_none=True)
    checksum = canonical(payload)

    with pool.connection() as conn:
        run = ready_run(conn, run_id)
        ensure_baseline(conn, run)
        roster = intake_roster(conn, run_id)
        unknown = sorted(set(ids) - set(roster))
        if unknown:
            raise Problem(422, "umbrella_not_in_batch",
                          f"Not a pending umbrella of this batch: {', '.join(unknown[:5])}.")
        if data.sheet == "intake":
            raise Problem(409, "sheet_reserved", "The intake sheet is reserved for the run's own readings.")

        model, threshold = model_for(conn, run)

        existing_by_key = store.sheet_by_key(conn, run_id, actor_id, key)
        if existing_by_key is not None:
            if existing_by_key["checksum"] != checksum:
                raise Problem(409, "request_key_conflict", "Use a different idempotency key for this supplement.")
            sheet = existing_by_key
            created = False
        else:
            try:
                with conn.transaction():
                    sheet, created = store.create_sheet(
                        conn, run_id, data.sheet, "supplement", checksum, actor_id, key,
                    )
            except UniqueViolation:
                # An identical request may have won the race; compare its payload.
                raced = store.sheet_by_key(conn, run_id, actor_id, key)
                if raced is None or raced["checksum"] != checksum:
                    raise Problem(409, "request_key_conflict",
                                  "Use a different idempotency key for this supplement.") from None
                sheet, created = raced, False
            if sheet["kind"] != "supplement":
                raise Problem(409, "sheet_reserved", "That sheet name is reserved for this run.")
            if not created and key is None and sheet["checksum"] == checksum:
                # Retrying the very same submission without a key is a no-op.
                return supplement_result(conn, run_id, sheet, ids, created=False)

        states = {}
        for umbrella_id in sorted(ids):
            state = workbench.lock_state(conn, run_id, umbrella_id)
            if state is None:
                raise Problem(422, "umbrella_not_in_batch", "Not a pending umbrella of this batch.")
            states[umbrella_id] = state

        created_ids = []
        for reading in data.readings:
            merged = merged_reading(roster[reading.id]["reading"], reading_values(reading))
            probability = float(algorithm.score(model, [merged])[0])
            rec = measurement.recommendation(probability, threshold, merged["salvage_parts"])
            stored, is_new = store.insert_reading(
                conn, run_id, sheet["id"], reading.id, merged, probability, rec,
            )
            if is_new:
                created_ids.append(stored)
            elif stored["reading"] != merged:
                raise Problem(409, "reading_conflict",
                              "That sheet already holds a different reading; use a re-check to change it.")

        for umbrella_id in sorted(ids):
            state = states[umbrella_id]
            readings = store.readings_for(conn, run_id, umbrella_id)
            if state["status"] == measurement.CLAIMED:
                item = workbench.item_for_umbrella(conn, run_id, umbrella_id)
                if item is not None:
                    newly = [row for row in created_ids if row["umbrella_id"] == umbrella_id]
                    _record_follow_ups(conn, item, newly, state["resolution"], sheet["sheet"])
                continue
            if state["status"] == measurement.AWAITING_REMEASURE:
                continue
            status, resolution, basis = measurement.reconcile(
                state["status"], state["resolution"], state["resolution_basis"], readings,
            )
            if (status, resolution, basis) != (state["status"], state["resolution"], state["resolution_basis"]):
                workbench.update_state(conn, run_id, umbrella_id, status, resolution, basis)

        audit.record(conn, actor_id, "measurement.supplemented", run_id,
                     {"sheet": data.sheet, "readings": len(ids), "created": created})
        return supplement_result(conn, run_id, sheet, ids, created)


def _record_follow_ups(conn, item, newly, disposition, sheet_name=None):
    for row in newly:
        if measurement.conflicts_with(row, disposition) or row["recommendation"] == measurement.MEASURE_AGAIN:
            workbench.add_follow_up(
                conn, item["id"], row["id"], "supplement-disagrees",
                {"sheet": sheet_name or row["sheet"], "donor_probability": row["donor_probability"],
                 "recommendation": row["recommendation"], "disposition": disposition},
            )
            workbench.mark_traced(conn, item["id"])


def supplement_result(conn, run_id, sheet, ids, created):
    rows = []
    for umbrella_id in ids:
        for row in store.readings_for(conn, run_id, umbrella_id):
            if str(row["sheet_id"]) == str(sheet["id"]):
                rows.append(reading_summary(row))
    return {
        "sheet": sheet["sheet"], "sheet_id": sheet["id"], "kind": sheet["kind"],
        "created": created, "checksum": sheet["checksum"],
        "readings": rows,
        "umbrellas": [umbrella_status(conn, run_id, umbrella_id) for umbrella_id in ids],
    }


def recheck(run_id, actor_id, data):
    with pool.connection() as conn:
        run = ready_run(conn, run_id)
        ensure_baseline(conn, run)
        roster = intake_roster(conn, run_id)
        if data.umbrella_id not in roster:
            raise Problem(404, "umbrella_missing", "Not a pending umbrella of this batch.")
        state = workbench.lock_state(conn, run_id, data.umbrella_id)
        if state is None:
            raise Problem(404, "umbrella_missing", "Not a pending umbrella of this batch.")
        if state["status"] == measurement.CLAIMED:
            raise Problem(409, "claim_finalized",
                          "This umbrella was already claimed; follow the original claim order.")
        if data.reading is not None and data.umbrella_id != data.reading.id:
            raise Problem(422, "reading_mismatch", "The re-check reading must belong to the same umbrella.")

        model, threshold = model_for(conn, run)
        reading_row = None
        if data.reading is not None:
            merged = merged_reading(roster[data.umbrella_id]["reading"], reading_values(data.reading))
            probability = float(algorithm.score(model, [merged])[0])
            rec = measurement.recommendation(probability, threshold, merged["salvage_parts"])
            sheet, _created = store.create_sheet(
                conn, run_id, f"recheck-{uuid4().hex[:16]}", "recheck",
                canonical({"umbrella_id": data.umbrella_id, "reading": merged}), actor_id, None,
            )
            reading_row, _new = store.insert_reading(
                conn, run_id, sheet["id"], data.umbrella_id, merged, probability, rec, commit=True,
            )

        decision = data.decision
        if decision is None:
            if reading_row is None:
                raise Problem(422, "decision_required", "Provide a decision or a re-check reading.")
            decision = reading_row["recommendation"]
            if decision not in measurement.DEFINITE:
                raise Problem(422, "cannot_adjudicate",
                              "The re-check reading is too close to the threshold; record a decision.")

        seen = [reading_summary(row) for row in store.readings_for(conn, run_id, data.umbrella_id)]
        event = workbench.create_recheck(
            conn, run_id, data.umbrella_id, actor_id, decision, data.note, seen,
            reading_row["id"] if reading_row is not None else None,
        )
        store.settle(conn, run_id, data.umbrella_id, event["id"])
        workbench.update_state(conn, run_id, data.umbrella_id, measurement.RESOLVED, decision,
                               measurement.RECHECK)
        audit.record(conn, actor_id, "measurement.rechecked", run_id,
                     {"umbrella_id": data.umbrella_id, "decision": decision, "readings": len(seen)})
        return {
            **event,
            "decided_by": event["decided_by"],
            "seen": seen,
            "umbrella": umbrella_status(conn, run_id, data.umbrella_id),
        }


def list_rechecks(run_id):
    with pool.connection() as conn:
        ready_run(conn, run_id)
        return workbench.rechecks(conn, run_id)


def list_sheets(run_id):
    with pool.connection() as conn:
        ready_run(conn, run_id)
        grouped = store.readings_by_umbrella(conn, run_id)
        rows = []
        for sheet in store.sheets(conn, run_id):
            rows.append({
                "sheet": sheet["sheet"], "sheet_id": sheet["id"], "kind": sheet["kind"],
                "created_at": sheet["created_at"],
                "readings": [
                    reading_summary(row)
                    for readings in grouped.values() for row in readings
                    if str(row["sheet_id"]) == str(sheet["id"])
                ],
            })
        return rows


def umbrellas(run_id, umbrella_id=None):
    with pool.connection() as conn:
        ready_run(conn, run_id)
        rows = workbench.states(conn, run_id)
        if umbrella_id is not None:
            rows = [row for row in rows if row["umbrella_id"] == umbrella_id]
            if not rows:
                raise Problem(404, "umbrella_missing", "Not a pending umbrella of this batch.")
        grouped = store.readings_by_umbrella(conn, run_id)
        result = []
        for row in rows:
            item = workbench.item_for_umbrella(conn, run_id, row["umbrella_id"])
            result.append({
                "umbrella_id": row["umbrella_id"], "status": row["status"],
                "resolution": row["resolution"], "resolution_basis": row["resolution_basis"],
                "updated_at": row["updated_at"],
                "readings": [reading_summary(reading) for reading in grouped.get(row["umbrella_id"], [])],
                "claim": None if item is None else {
                    "order_id": item["order_id"], "item_id": item["id"],
                    "disposition": item["disposition"], "status": item["status"],
                },
            })
        return result if umbrella_id is None else result[0]
