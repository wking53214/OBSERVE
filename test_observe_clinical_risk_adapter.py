"""
Tests: observe_clinical_risk_adapter.py
=======================================

Unit tests for the GSA adapter modules in observe_clinical_risk_adapter.py.
Run: python3 -m pytest test_observe_clinical_risk_adapter.py -v
"""

import unittest

import observe_clinical_risk_adapter
from observe_clinical_risk_adapter import CoreOrchestratorBinder, RegimeClassificationModule


class TestRegimeClassificationModule(unittest.TestCase):

    def test_empty_regime_distribution_is_not_classified_stable(self):
        """No data is not evidence of stability: an empty distribution escalates."""
        payload = RegimeClassificationModule().process({"fused_result": {}})
        verdict = payload["verdict"]
        self.assertTrue(verdict["escalation_required"])
        self.assertNotEqual(verdict["classified_regime"], "stable")
        self.assertTrue(payload["_gaps_headers"]["risk_metrics"]["escalation_required"])


class TestZeroHeartRate(unittest.TestCase):
    """No pulse or a sensor that is off: a person is needed either way."""

    def _run(self, heart_rate):
        vitals = {"patient_id": "P", "heart_rate": heart_rate, "oxygen_saturation": 98.0, "respiratory_rate": 20.0,
                  "temperature": 37.0, "context": {"age_months": 96}}
        return CoreOrchestratorBinder().process({"vitals": vitals})["verdict"]

    def test_zero_is_a_warning_and_escalates(self):
        for zero in (0, 0.0):
            verdict = self._run(zero)
            self.assertEqual((verdict["classified_regime"], verdict["escalation_required"]), ("warning", True))

    def test_a_low_but_nonzero_rate_has_no_rule_here(self):
        """Recorded, not endorsed: docs/CLINICAL_SCORING.md Q4a.2 asks a clinician."""
        self.assertEqual(self._run(20)["classified_regime"], "stable")

    def test_a_critical_patient_stays_critical(self):
        payload = {"vitals": {"heart_rate": 0}, "fused_result": {"regime_distribution": {"critical": 0.9, "stable": 0.1}}}
        verdict = RegimeClassificationModule().process(payload)["verdict"]
        self.assertEqual((verdict["classified_regime"], verdict["escalation_required"]), ("critical", True))


class TestRegistrationCheck(unittest.TestCase):
    """The check is about registration. It is not a security check, and its name no longer says otherwise."""

    def test_registered_modules_pass(self):
        self.assertTrue(CoreOrchestratorBinder().check_modules_registered())

    def test_a_module_nobody_registered_is_refused(self):
        class NotRegistered:
            pass

        original = observe_clinical_risk_adapter.FusionEngineModule
        observe_clinical_risk_adapter.FusionEngineModule = NotRegistered
        try:
            binder = CoreOrchestratorBinder()
            with self.assertRaisesRegex(PermissionError, "Module is not registered: NotRegistered"):
                binder.check_modules_registered()
        finally:
            observe_clinical_risk_adapter.FusionEngineModule = original


if __name__ == "__main__":
    unittest.main()
