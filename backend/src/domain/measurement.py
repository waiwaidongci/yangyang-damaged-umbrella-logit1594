"""Reconcile several measurement sheets for the same pending umbrella.

A batch of pending umbrellas can carry two (or more) measuring sheets.  Every
reading is scored with the one model fitted for the batch.  Readings that
reach the same definite destination ("keep-for-repair" or "parts-donor")
proceed to the normal handoff.  Readings that disagree wait for a workbench
re-measure.  A re-measure only adjudicates the readings that were booked when
it happened; later supplements are compared against that decision and can
re-open an unclaimed umbrella or trigger a trace on an already-claimed order.
"""

NEAR_THRESHOLD = 0.12
MEASURE_AGAIN = "measure-fitting-again"
KEEP_FOR_REPAIR = "keep-for-repair"
PARTS_DONOR = "parts-donor"
DEFINITE = (KEEP_FOR_REPAIR, PARTS_DONOR)

RESOLVED = "resolved"
AWAITING_REMEASURE = "awaiting-remeasure"
CLAIMED = "claimed"

AGREEMENT = "agreement"
RECHECK = "recheck"
CLAIM_BASIS = "claim"


def recommendation(probability, threshold, salvage_parts):
    """Turn one sheet's donor probability into a workbench destination."""
    if abs(probability - threshold) < NEAR_THRESHOLD:
        return MEASURE_AGAIN
    if probability >= threshold and salvage_parts > 0:
        return PARTS_DONOR
    return KEEP_FOR_REPAIR


def _recommendations(readings):
    return [row["recommendation"] for row in readings]


def _is_settled(row):
    settled = row.get("settled")
    if settled is not None:
        return bool(settled)
    return row.get("settled_at") is not None


def _unsettled(readings):
    return [row for row in readings if not _is_settled(row)]


def initial_state(readings):
    """State implied by the intake sheet before any supplement arrives."""
    recs = _recommendations(readings)
    if recs and all(rec in DEFINITE for rec in recs) and len(set(recs)) == 1:
        return RESOLVED, recs[0], AGREEMENT
    return AWAITING_REMEASURE, None, None


def reconcile(status, resolution, basis, readings):
    """Update an unclaimed umbrella after readings were booked.

    - An umbrella already waiting for a workbench re-measure stays waiting:
      only a re-check clears it.
    - After a re-check, only readings not settled by that re-check are compared
      with the adjudicated decision.  Later agreement keeps the decision; any
      disagreement or near-threshold reading re-opens the umbrella.
    - Otherwise all booked readings must agree on a definite destination.
    """
    if status == CLAIMED:
        return status, resolution, CLAIM_BASIS
    if status == AWAITING_REMEASURE:
        return status, None, None

    if basis == RECHECK and resolution is not None:
        unsettled = _unsettled(readings)
        if all(row["recommendation"] == resolution for row in unsettled):
            return RESOLVED, resolution, RECHECK
        return AWAITING_REMEASURE, None, None

    unsettled = _unsettled(readings)
    if not unsettled:
        return status, resolution, basis
    recs = _recommendations(unsettled)
    if all(rec in DEFINITE for rec in recs) and len(set(recs)) == 1:
        return RESOLVED, recs[0], AGREEMENT
    return AWAITING_REMEASURE, None, None


def conflicts_with(reading, disposition):
    """Whether a newly booked reading differs from an adjudicated destination."""
    return reading["recommendation"] != disposition
