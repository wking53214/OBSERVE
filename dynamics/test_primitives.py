"""Tests for dynamics_core primitives: DeviationEnergy, RegimeClassifier, AuditLedger."""

import pytest

from dynamics_core import DeviationEnergy, RegimeClassifier, AuditLedger


# ---------------- DeviationEnergy ----------------

def test_energy_zero_at_baseline():
    e = DeviationEnergy(weights={"a": 1.0, "b": 2.0})
    assert e.energy({"a": 1.0, "b": 5.0}, {"a": 1.0, "b": 5.0}) == 0.0


def test_energy_increases_with_deviation():
    e = DeviationEnergy(weights={"a": 1.0})
    near = e.energy({"a": 0.0}, {"a": 1.0})
    far = e.energy({"a": 0.0}, {"a": 3.0})
    assert far > near > 0.0


def test_energy_respects_weights():
    light = DeviationEnergy(weights={"a": 1.0})
    heavy = DeviationEnergy(weights={"a": 4.0})
    assert heavy.energy({"a": 0.0}, {"a": 1.0}) == 4.0 * light.energy({"a": 0.0}, {"a": 1.0})


def test_energy_breakdown_sums_to_total():
    e = DeviationEnergy(weights={"a": 1.0, "b": 1.0})
    total, terms = e.energy({"a": 0.0, "b": 0.0}, {"a": 1.0, "b": 2.0}, breakdown=True)
    assert pytest.approx(total) == sum(terms.values())
    assert pytest.approx(terms["a"]) == 1.0 and pytest.approx(terms["b"]) == 4.0


def test_negative_weight_clamped_to_zero():
    e = DeviationEnergy(weights={"a": -5.0})
    assert e.energy({"a": 0.0}, {"a": 10.0}) == 0.0


def test_classify_thresholds():
    assert DeviationEnergy.classify(0.0) == "stable"
    assert DeviationEnergy.classify(1e-3) == "marginal"
    assert DeviationEnergy.classify(1.0) == "unstable"


def test_calibrate_moves_normal_sample_toward_target():
    e = DeviationEnergy(weights={"a": 1.0, "b": 1.0})
    baseline = {"a": 0.0, "b": 0.0}
    normals = [{"a": 2.0, "b": 4.0}, {"a": 1.8, "b": 3.8}, {"a": 2.2, "b": 4.2}]
    cal = e.calibrate(baseline, normals, target_energy=1e-3)
    energies = [cal.energy(baseline, s) for s in normals]
    mean_e = sum(energies) / len(energies)
    # within an order of magnitude of the target — calibration, not a guarantee
    assert 1e-4 < mean_e < 1e-2


def test_calibrate_empty_is_noop():
    e = DeviationEnergy(weights={"a": 1.0})
    assert e.calibrate({"a": 0.0}, []) is e


# ---------------- RegimeClassifier ----------------

def _scorers():
    return {
        "stable": lambda m: 1.0 if m.get("x", 0) < 1 else 0.0,
        "warning": lambda m: 1.0 if 1 <= m.get("x", 0) < 2 else 0.0,
        "critical": lambda m: 1.0 if m.get("x", 0) >= 2 else 0.0,
    }


def test_regime_picks_dominant():
    rc = RegimeClassifier(_scorers())
    assert rc.classify({"x": 2.5}).regime == "critical"
    assert rc.classify({"x": 0.0}).regime == "stable"


def test_regime_all_zero_returns_default():
    rc = RegimeClassifier({"a": lambda m: 0.0, "b": lambda m: 0.0}, default_state="a")
    prof = rc.classify({})
    assert prof.regime == "a" and prof.confidence == 1.0 and prof.entropy == 0.0


def test_regime_hysteresis_holds_previous_on_tie():
    # two states scoring equally; with a previous state, hysteresis should hold it
    rc = RegimeClassifier({"a": lambda m: 1.0, "b": lambda m: 1.0}, hysteresis=0.5)
    prof = rc.classify({}, previous="b")
    assert prof.regime == "b"


def test_regime_entropy_nonneg_and_scores_normalized():
    rc = RegimeClassifier(_scorers())
    prof = rc.classify({"x": 1.5})
    assert prof.entropy >= 0.0
    assert pytest.approx(sum(prof.scores.values()), abs=1e-6) == 1.0


def test_regime_empty_scorers_rejected():
    with pytest.raises(ValueError):
        RegimeClassifier({})


# ---------------- AuditLedger ----------------

def test_append_grows_and_verifies():
    led = AuditLedger()
    assert len(led) == 0
    led.append("actor", "act", {"v": 1})
    led.append("actor", "act", {"v": 2})
    assert len(led) == 2
    assert led.verify() is True


def test_verify_detects_payload_tamper():
    led = AuditLedger()
    led.append("a", "x", {"v": 1})
    led.append("a", "x", {"v": 2})
    # tamper with a sealed entry's payload directly
    led._entries[0].payload["v"] = 999
    assert led.verify() is False


def test_tip_advances_each_append():
    led = AuditLedger()
    t0 = led.tip
    led.append("a", "x", {"v": 1})
    t1 = led.tip
    led.append("a", "x", {"v": 2})
    t2 = led.tip
    assert t0 != t1 != t2 and t0 != t2


def test_replay_returns_entries_in_order():
    led = AuditLedger()
    led.append("a", "x", {"v": 1})
    led.append("a", "y", {"v": 2})
    rep = led.replay()
    assert [r["action"] for r in rep] == ["x", "y"]
    assert [r["payload"]["v"] for r in rep] == [1, 2]


def test_empty_ledger_verifies():
    assert AuditLedger().verify() is True
