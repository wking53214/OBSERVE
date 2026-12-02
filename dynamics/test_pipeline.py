"""Tests for the generic pipeline: ArtifactSuppressor, TemporalEngine,
KalmanSmoother, Calibrator, DriftDetector, Detector."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from dynamics_core import (
    ArtifactSuppressor, TemporalEngine, KalmanSmoother, Calibrator,
    DriftDetector, Detector, ChannelSpec, Sample,
)


T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)


def _spec(name, lo=0.0, hi=200.0, mad=1.0, adverse=1, dw=1.0, mw=1.0, ms=1.0):
    return ChannelSpec(name, lo, hi, mad, adverse, dw, mw, ms)


def _sample(i, **channels):
    return Sample(timestamp=T0 + timedelta(seconds=30 * i), channels=dict(channels))


# ---------------- ArtifactSuppressor ----------------

def test_hard_range_value_nulled_and_flagged():
    sup = ArtifactSuppressor([_spec("hr", lo=20.0, hi=300.0)])
    out = sup.suppress("p", _sample(0, hr=500.0))
    assert out.channels["hr"] is None and out.artifact_suppressed is True


def test_none_passes_through_unflagged():
    sup = ArtifactSuppressor([_spec("hr")])
    out = sup.suppress("p", _sample(0, hr=None))
    assert out.channels["hr"] is None and out.artifact_suppressed is False


def test_spike_beyond_mad_is_caught():
    sup = ArtifactSuppressor([_spec("hr", lo=0.0, hi=1000.0, mad=2.0)], k=5.0)
    for i in range(6):                    # build a tight baseline ~100
        sup.suppress("p", _sample(i, hr=100.0 + (i % 2)))
    out = sup.suppress("p", _sample(6, hr=400.0))   # huge jump
    assert out.channels["hr"] is None and out.artifact_suppressed is True


def test_clustered_values_not_falsely_flagged():
    # values pinned near a ceiling with sub-unit wiggle must survive (MAD floor)
    sup = ArtifactSuppressor([_spec("spo2", lo=50.0, hi=100.0, mad=1.0)], k=5.0)
    flagged = False
    for i in range(10):
        out = sup.suppress("p", _sample(i, spo2=99.0 + (0.3 if i % 2 else 0.0)))
        flagged = flagged or out.artifact_suppressed
    assert flagged is False


def test_unspecced_channel_carried_through():
    sup = ArtifactSuppressor([_spec("hr")])
    out = sup.suppress("p", _sample(0, hr=100.0, temperature=37.5))
    assert out.channels["temperature"] == 37.5


# ---------------- TemporalEngine ----------------

def test_insufficient_data_below_four_samples():
    te = TemporalEngine(["hr"])
    for i in range(3):
        te.ingest("p", _sample(i, hr=100.0))
    assert te.extract("p").status == "INSUFFICIENT_DATA"


def test_ok_with_enough_points_and_slope_sign():
    te = TemporalEngine(["hr"])
    for i in range(6):
        te.ingest("p", _sample(i, hr=100.0 + 5.0 * i))   # rising
    res = te.extract("p")
    assert res.status == "OK"
    assert res.features["hr_slope"] > 0.0
    assert res.features["hr_momentum"] > 0.0


def test_missing_channel_makes_insufficient():
    te = TemporalEngine(["hr", "rr"])
    for i in range(6):
        te.ingest("p", _sample(i, hr=100.0))   # rr never present
    assert te.extract("p").status == "INSUFFICIENT_DATA"


# ---------------- KalmanSmoother ----------------

def test_kalman_deterministic():
    a, b = KalmanSmoother(2), KalmanSmoother(2)
    obs = [np.array([1.0, 2.0]), np.array([1.5, 1.0]), np.array([0.5, 0.0])]
    ra = [a.step(o) for o in obs]
    rb = [b.step(o) for o in obs]
    assert all(np.allclose(x, y) for x, y in zip(ra, rb))


def test_kalman_tracks_toward_observation():
    k = KalmanSmoother(1)
    last = None
    for _ in range(20):
        last = k.step(np.array([5.0]))[0]
    assert 4.0 < last <= 5.0   # converges toward the steady observation


# ---------------- Calibrator ----------------

def test_calibrator_midpoint_and_monotonic():
    c = Calibrator()
    assert pytest.approx(c.calibrate(0.5), abs=1e-9) == 0.5
    assert c.calibrate(0.2) < c.calibrate(0.5) < c.calibrate(0.8)


def test_calibrator_bounds():
    c = Calibrator()
    assert 0.0 <= c.calibrate(-5.0) <= 1.0
    assert 0.0 <= c.calibrate(5.0) <= 1.0


# ---------------- DriftDetector ----------------

def test_drift_inactive_before_activation():
    d = DriftDetector(activation=10, center=0.3, max_dev=0.15)
    for _ in range(5):
        d.observe(0.9)
    assert d.active() is False


def test_drift_active_when_mean_departs_center():
    d = DriftDetector(activation=10, center=0.3, max_dev=0.15)
    for _ in range(12):
        d.observe(0.9)
    assert d.active() is True


# ---------------- Detector ----------------

def _detector():
    specs = [_spec("x", lo=0.0, hi=100.0, mad=1.0, adverse=1, dw=2.0, mw=1.0, ms=5.0)]
    return Detector(specs, baselines_fn=lambda ctx: {"x": 10.0}, rules=[], enable_drift=False)


def test_detector_warming_up_then_ok():
    d = _detector()
    out = d.process("p", _sample(0, x=10.0), None)
    assert out["status"] == "warming_up"
    for i in range(1, 5):
        out = d.process("p", _sample(i, x=10.0), None)
    assert out["status"] == "ok"


def test_detector_zero_anchored_at_baseline():
    d = _detector()
    out = None
    for i in range(6):
        out = d.process("p", _sample(i, x=10.0), None)   # flat, at baseline
    assert out["risk"] < 0.2   # baseline + flat -> low


def test_detector_risk_rises_with_adverse_input():
    d = _detector()
    out = None
    for i in range(6):
        out = d.process("p", _sample(i, x=10.0 + 12.0 * i), None)   # climbing well above baseline
    assert out["risk"] > 0.5


def test_detector_deterministic_across_instances():
    seq = [_sample(i, x=10.0 + 3.0 * i) for i in range(8)]
    a, b = _detector(), _detector()
    ra = [a.process("p", s, None).get("risk") for s in seq]
    rb = [b.process("p", s, None).get("risk") for s in seq]
    assert ra == rb


def test_detector_audit_grows_and_verifies():
    d = _detector()
    for i in range(6):
        d.process("p", _sample(i, x=10.0), None)
    assert len(d.audit) >= 1 and d.audit.verify() is True


def test_detector_handles_missing_channel_without_crashing():
    d = _detector()
    for i in range(6):
        d.process("p", _sample(i, x=None), None)   # channel always missing
    # never produces a malformed record; stays warming_up safely
    out = d.process("p", _sample(6, x=None), None)
    assert out["status"] in ("warming_up", "ok")


def test_detector_requires_specs():
    with pytest.raises(ValueError):
        Detector([], baselines_fn=lambda c: {}, rules=[])
