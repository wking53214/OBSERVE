"""clinician_review: a reviewer's decision is recorded beside the system output and changes nothing else (DR-G3-006).

Run: python3 -m pytest test_clinician_review.py -v
"""

import copy
import unittest
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from clinician_review import REVIEW_ACTION, record_review, reviewed_regime
from observe_consolidated import ObserveClinicalEngine, OperationalRegime, VitalsSnapshot


def make_vitals(**overrides) -> VitalsSnapshot:
    defaults = dict(
        patient_id="P-REV",
        timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
        heart_rate=100.0,
        oxygen_saturation=97.0,
        respiratory_rate=24.0,
        temperature=37.0,
        context={"age_months": 24},
    )
    defaults.update(overrides)
    return VitalsSnapshot(**defaults)


def _comparable(verdict):
    """A verdict without its wall-clock timestamp and its ledger position, which differ between runs by design."""
    data = asdict(verdict)
    data.pop("timestamp")
    data.pop("audit_hash")
    return data


class ClinicianReviewTests(unittest.TestCase):
    def setUp(self):
        self.engine = ObserveClinicalEngine()
        self.verdict = self.engine.evaluate(make_vitals())

    def test_without_a_review_the_system_regime_stands_and_nothing_is_recorded(self):
        before = copy.deepcopy(self.engine.audit_ledger.entries)
        self.assertIs(reviewed_regime(self.engine, self.verdict), self.verdict.regime)
        self.assertEqual(self.engine.audit_ledger.entries, before)

    def test_an_override_is_recorded_beside_the_verdict_and_the_verdict_is_unchanged(self):
        self.assertEqual(self.verdict.regime, OperationalRegime.STABLE)
        verdict_before = asdict(self.verdict)
        recorded = record_review(self.engine, self.verdict, reviewer="reviewer-1",
                                 regime=OperationalRegime.WARNING, reason="looks unwell at the bedside")
        self.assertEqual(asdict(self.verdict), verdict_before)
        self.assertEqual(reviewed_regime(self.engine, self.verdict), OperationalRegime.WARNING)

        entry = self.engine.audit_ledger.entries[-1]
        self.assertEqual(entry["action"], REVIEW_ACTION)
        self.assertEqual(entry["immutable_hash"], recorded["review_audit_hash"])
        self.assertEqual(entry["patient_id"], self.engine.audit_ledger.entries[-2]["patient_id"])
        self.assertEqual(entry["data"]["reviews_audit_hash"], self.verdict.audit_hash)
        self.assertEqual(entry["data"]["decision_fingerprint"], self.verdict.decision_fingerprint)
        self.assertEqual(entry["data"]["system_regime"], "stable")
        self.assertEqual(entry["data"]["system_risk_score"], self.verdict.risk_score)
        self.assertEqual(entry["data"]["reviewer"], "reviewer-1")
        self.assertEqual(entry["data"]["reviewer_regime"], "warning")
        self.assertTrue(entry["data"]["overrides"])
        self.assertEqual(entry["data"]["reason"], "looks unwell at the bedside")
        self.assertTrue(self.engine.audit_ledger.verify_integrity())

    def test_agreement_is_recorded_as_not_an_override(self):
        recorded = record_review(self.engine, self.verdict, reviewer="reviewer-1",
                                 regime=self.verdict.regime, reason="agree")
        self.assertFalse(recorded["overrides"])
        self.assertIs(reviewed_regime(self.engine, self.verdict), self.verdict.regime)

    def test_the_latest_review_stands(self):
        record_review(self.engine, self.verdict, reviewer="reviewer-1", regime=OperationalRegime.CRITICAL, reason="first")
        record_review(self.engine, self.verdict, reviewer="reviewer-2", regime=OperationalRegime.CAUTION, reason="second")
        self.assertEqual(reviewed_regime(self.engine, self.verdict), OperationalRegime.CAUTION)

    def test_a_review_of_one_verdict_does_not_apply_to_another(self):
        later = self.engine.evaluate(make_vitals(timestamp=datetime(2026, 1, 1, 0, 5, tzinfo=timezone.utc)))
        record_review(self.engine, self.verdict, reviewer="reviewer-1", regime=OperationalRegime.CRITICAL, reason="r")
        self.assertIs(reviewed_regime(self.engine, later), later.regime)

    def test_refuses_an_incomplete_review_or_an_unrecorded_verdict(self):
        before = len(self.engine.audit_ledger.entries)
        with self.assertRaises(ValueError):
            record_review(self.engine, self.verdict, reviewer=" ", regime=OperationalRegime.WARNING, reason="r")
        with self.assertRaises(ValueError):
            record_review(self.engine, self.verdict, reviewer="reviewer-1", regime=OperationalRegime.WARNING, reason="")
        with self.assertRaises(TypeError):
            record_review(self.engine, self.verdict, reviewer="reviewer-1", regime="warning", reason="r")
        other = ObserveClinicalEngine().evaluate(make_vitals())
        with self.assertRaises(ValueError):
            record_review(self.engine, other, reviewer="reviewer-1", regime=OperationalRegime.WARNING, reason="r")
        self.assertEqual(len(self.engine.audit_ledger.entries), before)

    def test_a_review_does_not_change_later_verdicts(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        readings = [make_vitals(timestamp=start + timedelta(minutes=i), oxygen_saturation=o2, heart_rate=hr)
                    for i, (o2, hr) in enumerate([(97.0, 100.0), (86.0, 160.0), (85.0, 165.0), (84.0, 170.0)])]
        plain, reviewed = ObserveClinicalEngine(), ObserveClinicalEngine()
        for i, reading in enumerate(readings):
            a, b = plain.evaluate(reading), reviewed.evaluate(reading)
            self.assertEqual(_comparable(a), _comparable(b))
            if i == 0:
                record_review(reviewed, b, reviewer="reviewer-1", regime=OperationalRegime.CRITICAL, reason="r")


if __name__ == "__main__":
    unittest.main(verbosity=2)
