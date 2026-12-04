"""A human reviewer's decision about an OBSERVE verdict, recorded beside the system output (finding DR-G3-006).

OBSERVE is not for clinical use (README). Recording a review does not change that: it is a seam for a reviewer's
decision to be kept with the output it overrides, not a validation of either.

The engine's output is never changed. `record_review` appends one CLINICIAN_REVIEW entry to the engine's own
hash-chained audit ledger. The entry names the verdict it reviews by audit_hash and decision_fingerprint, and carries
the system's recorded regime and risk next to the reviewer's regime, who decided and why. `reviewed_regime` answers
which regime stands for that verdict: the latest recorded reviewer regime, or the verdict's own regime when nobody has
reviewed it. With no review, every existing output is exactly what it was.

A review does not feed back into the engine. The escalation policy, the state commitments and every later verdict are
computed exactly as they would have been without it. observe_consolidated.py is a byte-identical copy of
observe-perceive and is not edited here, so this module uses only its public ledger (`append`, `iter_all`).
"""

from typing import Any, Dict, Optional

from observe_consolidated import FusedVerdict, ObserveClinicalEngine, OperationalRegime

REVIEW_ACTION = "CLINICIAN_REVIEW"


def _recorded_entry(engine: ObserveClinicalEngine, verdict: FusedVerdict) -> Optional[Dict[str, Any]]:
    """The engine's ledger entry for this verdict, or None if the ledger does not hold it."""
    if not verdict.audit_hash:
        return None
    for entry in engine.audit_ledger.iter_all(retained_first=True):
        if entry.get("immutable_hash") == verdict.audit_hash and entry.get("action") != REVIEW_ACTION:
            return entry
    return None


def record_review(engine: ObserveClinicalEngine, verdict: FusedVerdict, *, reviewer: str,
                  regime: OperationalRegime, reason: str) -> Dict[str, Any]:
    """Record a reviewer's regime for `verdict` in `engine`'s audit ledger and return what was recorded.

    `regime` equal to the system's regime records agreement (`overrides` False). The verdict object is not modified.
    Refuses a review without a named reviewer or a reason, and a verdict this engine's ledger does not hold."""
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("a review must name its reviewer")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("a review must state its reason")
    if not isinstance(regime, OperationalRegime):
        raise TypeError(f"regime must be an OperationalRegime, not {type(regime).__name__}")
    entry = _recorded_entry(engine, verdict)
    if entry is None:
        raise ValueError("this verdict has no entry in this engine's audit ledger; only a recorded verdict can be reviewed")
    system = entry["data"]["verdict"]
    data = {
        "reviews_audit_hash": verdict.audit_hash,
        "decision_fingerprint": entry["data"].get("decision_fingerprint", ""),
        "system_regime": system["regime"],
        "system_risk_score": system["risk_score"],
        "reviewer": reviewer,
        "reviewer_regime": regime.value,
        "overrides": regime.value != system["regime"],
        "reason": reason,
    }
    review_hash = engine.audit_ledger.append(entry["patient_id"], REVIEW_ACTION, data)
    return {**data, "review_audit_hash": review_hash}


def reviewed_regime(engine: ObserveClinicalEngine, verdict: FusedVerdict) -> OperationalRegime:
    """The latest reviewer regime recorded for `verdict` in `engine`'s ledger, else the verdict's own regime."""
    latest = verdict.regime
    if not verdict.audit_hash:
        return latest
    for entry in engine.audit_ledger.iter_all():
        if entry.get("action") == REVIEW_ACTION and entry["data"].get("reviews_audit_hash") == verdict.audit_hash:
            latest = OperationalRegime(entry["data"]["reviewer_regime"])
    return latest
