import json

import pytest

from src.domain import measurement
from src.domain.algorithm import evaluate, fitted, score
from src.domain.contract import Parameters
from src.domain.fixture import sample_rows


def reading(rec, settled=False, probability=0.5):
    return {"recommendation": rec, "settled": settled, "donor_probability": probability}


def test_recommendation_boundaries():
    assert measurement.recommendation(0.30, 0.55, 3) == "keep-for-repair"
    assert measurement.recommendation(0.80, 0.55, 3) == "parts-donor"
    assert measurement.recommendation(0.55, 0.55, 3) == "measure-fitting-again"
    assert measurement.recommendation(0.44, 0.55, 3) == "measure-fitting-again"
    # A donor probability with nothing salvageable stays in the repair basket.
    assert measurement.recommendation(0.80, 0.55, 0) == "keep-for-repair"


def test_agreeing_sheets_keep_normal_handoff():
    status, resolution, basis = measurement.initial_state([reading("keep-for-repair")])
    assert (status, resolution, basis) == ("resolved", "keep-for-repair", "agreement")

    status, resolution, basis = measurement.reconcile(
        "resolved", "keep-for-repair", "agreement",
        [reading("keep-for-repair"), reading("keep-for-repair")],
    )
    assert (status, resolution, basis) == ("resolved", "keep-for-repair", "agreement")


def test_disagreeing_sheets_wait_for_recheck():
    status, resolution, basis = measurement.reconcile(
        "resolved", "parts-donor", "agreement",
        [reading("parts-donor"), reading("keep-for-repair")],
    )
    assert status == "awaiting-remeasure"
    assert resolution is None and basis is None


def test_near_threshold_sheet_waits_for_recheck():
    status, resolution, _ = measurement.reconcile(
        "resolved", "parts-donor", "agreement",
        [reading("parts-donor"), reading("measure-fitting-again")],
    )
    assert status == "awaiting-remeasure" and resolution is None


def test_supplements_cannot_clear_an_awaiting_umbrella():
    status, resolution, basis = measurement.reconcile(
        "awaiting-remeasure", None, None,
        [reading("parts-donor"), reading("parts-donor")],
    )
    assert (status, resolution, basis) == ("awaiting-remeasure", None, None)


def test_recheck_only_adjudicates_the_readings_it_saw():
    # The re-check decision was keep-for-repair over the two settled readings.
    status, resolution, basis = measurement.reconcile(
        "resolved", "keep-for-repair", "recheck",
        [reading("parts-donor", settled=True), reading("keep-for-repair", settled=True),
         reading("keep-for-repair", settled=False)],
    )
    assert (status, resolution, basis) == ("resolved", "keep-for-repair", "recheck")

    # A later supplement that disagrees re-opens the umbrella.
    status, resolution, basis = measurement.reconcile(
        "resolved", "keep-for-repair", "recheck",
        [reading("parts-donor", settled=True), reading("keep-for-repair", settled=True),
         reading("keep-for-repair", settled=False), reading("parts-donor", settled=False)],
    )
    assert status == "awaiting-remeasure" and resolution is None


def test_settled_at_rows_are_treated_as_settled():
    # Database rows carry settled_at rather than a settled boolean.
    status, resolution, _ = measurement.reconcile(
        "resolved", "keep-for-repair", "recheck",
        [{"recommendation": "parts-donor", "settled_at": "then"},
         {"recommendation": "keep-for-repair", "settled_at": None}],
    )
    assert (status, resolution) == ("resolved", "keep-for-repair")


def test_claimed_umbrella_keeps_its_original_resolution():
    status, resolution, basis = measurement.reconcile(
        "claimed", "parts-donor", "claim",
        [reading("keep-for-repair", settled=False)],
    )
    assert (status, resolution, basis) == ("claimed", "parts-donor", "claim")
    assert measurement.conflicts_with(reading("keep-for-repair"), "parts-donor")


def test_one_fit_scores_every_sheet():
    rows = sample_rows()
    result = evaluate(rows, Parameters())
    pending = [row for row in rows if not row["observed"]]
    sheet_a = score(result["model"], pending)
    for record, probability in zip(result["records"], sheet_a):
        assert abs(record["donor_probability"] - round(float(probability), 6)) < 1e-6

    # A second sheet is scored by the same persisted model, not a refit.
    strongest = dict(pending[0], broken_ribs=8, matching_spares=0, latch_fit_pct=10.0,
                     hinge_slack_mm=7.0)
    sheet_b = score(result["model"], [strongest])[0]
    assert sheet_b > 0.9


def test_fitted_model_round_trips_through_json():
    rows = sample_rows()
    model = fitted([row for row in rows if row["observed"]])
    restored = json.loads(json.dumps(model))
    candidates = [row for row in rows if not row["observed"]][:5]
    original = score(model, candidates)
    copied = score(restored, candidates)
    for left, right in zip(original, copied):
        assert abs(float(left) - float(right)) < 1e-12
