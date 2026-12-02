"""Estimate the donor designation for umbrellas eligible for repair intake."""

import numpy as np
from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from src.domain.measurement import recommendation
from src.domain.numeric import number


SEED = 1552


def design(rows):
    return np.asarray([
        (r["broken_ribs"], r["matching_spares"], r["latch_fit_pct"], r["hinge_slack_mm"],
         max(0, r["broken_ribs"] - r["matching_spares"]) * (1 - r["latch_fit_pct"] / 100))
        for r in rows
    ])


def fitted(history):
    """Fit the shared donor model once and return JSON-safe parameters."""
    features = design(history)
    scale = StandardScaler().fit(features)
    labels = [r["was_donor"] for r in history]
    model = LogisticRegression(C=3.0, max_iter=500).fit(scale.transform(features), labels)
    return {
        "mean": [float(value) for value in scale.mean_],
        "scale": [float(value) for value in scale.scale_],
        "coef": [float(value) for value in model.coef_[0]],
        "intercept": float(model.intercept_[0]),
    }


def score(model, rows):
    """Apply one previously fitted model to any number of reading sets."""
    features = design(rows)
    mean = np.asarray(model["mean"], dtype=float)
    scale = np.asarray(model["scale"], dtype=float)
    coefficients = np.asarray(model["coef"], dtype=float)
    z = ((features - mean) / scale) @ coefficients + float(model["intercept"])
    return expit(z)


def estimate(history, candidates):
    return score(fitted(history), candidates)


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
    holdout = score(fitted(train), test)
    fit = fitted(history)
    candidates = pending or test
    estimates = score(fit, pending) if pending else holdout
    records = []
    for row, probability in zip(candidates, estimates):
        disposition = recommendation(probability, params.donor_threshold, row["salvage_parts"])
        records.append({
            "id": row["id"], "frame_family": row["frame_family"],
            "donor_probability": number(probability), "recommendation": disposition,
            "matched_requests": row["matched_requests"], "salvage_parts": row["salvage_parts"],
            "review": disposition == "measure-fitting-again",
        })
    return {
        "metrics": {"holdout_donor_auc": number(roc_auc_score(actual, holdout)),
                    "holdout_donor_brier": number(brier_score_loss(actual, holdout))},
        "diagnostics": {"holdout_umbrellas": len(test), "threshold": params.donor_threshold,
                        "release_source": "pending" if pending else "held-out-replay"},
        # One fitted model is shared by every measurement sheet in this batch.
        "model": fit,
        "records": records,
    }
