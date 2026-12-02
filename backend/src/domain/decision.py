"""Handoff criterion for 失物雨具拆件配套分流."""


RULE = {"metric": 'holdout_donor_auc', "operator": '>=', "threshold": 0.83,
        "success_action": 'dispatch_umbrella_donor_benches', "fallback_action": 'recheck_umbrella_frame_compatibility'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value >= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
