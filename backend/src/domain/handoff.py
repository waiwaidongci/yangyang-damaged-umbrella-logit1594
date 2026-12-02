"""Fill donor workbench slots according to outstanding compatible part requests."""

from collections import Counter


def plan(records, capacity: int, claimed_ids=None) -> dict:
    claimed_ids = sorted(claimed_ids or ())
    waiting = [record for record in records if record.get("awaiting_remeasure")]
    candidates = sorted(
        (r for r in records if r["recommendation"] == "parts-donor" and not r.get("awaiting_remeasure")),
        key=lambda r: (-min(r["matched_requests"], r["salvage_parts"]), -r["donor_probability"], r["id"]),
    )
    items = candidates[:capacity]
    return {
        "capacity_unit": "donor_bench_slots", "items": items,
        "donors_by_frame_family": dict(sorted(Counter(r["frame_family"] for r in items).items())),
        "potential_parts": sum(r["salvage_parts"] for r in items),
        "deferred_donor_ids": [r["id"] for r in candidates[capacity:]],
        "refit_measurement_ids": sorted(r["id"] for r in records if r.get("awaiting_remeasure") or r["review"]),
        "awaiting_remeasure_ids": sorted(r["id"] for r in waiting),
        "claimed_ids": claimed_ids,
    }
