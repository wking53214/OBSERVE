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
