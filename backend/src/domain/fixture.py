"""Synthetic compatibility and condition measurements from 180 umbrellas."""

import numpy as np


def sample_rows():
    rng = np.random.default_rng(887)
    rows = []
    for i in range(180):
        broken = int(rng.integers(0, 8))
        spares = int(rng.integers(0, 7))
        fit = round(float(rng.uniform(20, 100)), 1)
        slack = round(float(rng.uniform(0.2, 4.0)), 2)
        score = 1.1 * (broken - spares) + .8 * slack - .05 * fit + .75 * max(0, broken - spares) * (1 - fit / 100)
        observed = i < 148
        rows.append({
            "id": f"umbrella-{i + 1:03d}", "frame_family": ("r55-a", "r60-b", "r70-c")[i % 3],
            "broken_ribs": broken, "matching_spares": spares, "latch_fit_pct": fit,
            "hinge_slack_mm": slack, "matched_requests": int(rng.integers(0, 10)),
            "salvage_parts": max(0, 9 - broken),
            "observed": int(observed), "was_donor": int(observed and score + rng.normal(0, 1.45) > 0),
        })
    return rows
