"""Estimate the donor designation for umbrellas eligible for repair intake."""

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from src.domain.numeric import number


SEED = 1552


def design(rows):
    return np.asarray([
        (r["broken_ribs"], r["matching_spares"], r["latch_fit_pct"], r["hinge_slack_mm"],
         max(0, r["broken_ribs"] - r["matching_spares"]) * (1 - r["latch_fit_pct"] / 100))
        for r in rows
    ])


def estimate(history, candidates):
    features = design(history)
    scale = StandardScaler().fit(features)
    labels = [r["was_donor"] for r in history]
    model = LogisticRegression(C=3.0, max_iter=500).fit(scale.transform(features), labels)
    return model.predict_proba(scale.transform(design(candidates)))[:, 1]


def evaluate(rows, params):
    ordered = sorted(rows, key=lambda row: row["id"])
    history = [r for r in ordered if r["observed"]]
    pending = [r for r in ordered if not r["observed"]]
    labels = [r["was_donor"] for r in history]
    if min(np.bincount(labels, minlength=2)) < 10:
        raise ValueError("Provide at least ten completed umbrellas for each repair outcome.")
    if any(r["was_donor"] for r in pending):
        raise ValueError("Pending umbrellas must use zero for was_donor.")
    train, test = train_test_split(history, test_size=.25, random_state=SEED, stratify=labels)
    actual = [r["was_donor"] for r in test]
    holdout = estimate(train, test)
    candidates = pending or test
    estimates = estimate(history, pending) if pending else holdout
    records = []
    for row, probability in zip(candidates, estimates):
        near = abs(probability - params.donor_threshold) < 0.12
        if near:
            recommendation = "measure-fitting-again"
        elif probability >= params.donor_threshold and row["salvage_parts"] > 0:
            recommendation = "parts-donor"
        else:
            recommendation = "keep-for-repair"
        records.append({
            "id": row["id"], "frame_family": row["frame_family"],
            "donor_probability": number(probability), "recommendation": recommendation,
            "matched_requests": row["matched_requests"], "salvage_parts": row["salvage_parts"],
            "review": bool(near),
        })
    return {
        "metrics": {"holdout_donor_auc": number(roc_auc_score(actual, holdout)),
                    "holdout_donor_brier": number(brier_score_loss(actual, holdout))},
        "diagnostics": {"holdout_umbrellas": len(test), "threshold": params.donor_threshold,
                        "release_source": "pending" if pending else "held-out-replay"},
        "records": records,
    }
