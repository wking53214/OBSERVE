"""Tests for the clinical layer: age_baselines, PediatricVitalsRule,
HeraldPipeline, trajectory behavior, and a full-harness regression."""

import random
from datetime import datetime, timedelta, timezone

import pytest

from herald import (
    age_baselines, clinical_baselines, PediatricVitalsRule,
    HeraldPipeline, VitalSnapshot, PatientContext,
)
from dynamics_core import Sample

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)


# ---------------- baselines + rule ----------------

def test_age_baselines_bands():
    assert age_baselines(0.5)["hr"] == 120.0      # infant
    assert age_baselines(3.0)["hr"] == 100.0      # early childhood
    assert age_baselines(10.0)["hr"] == 80.0      # child/older


def test_clinical_baselines_channel_named():
    b = clinical_baselines(PatientContext("p", 2.0))
    assert set(b) == {"heart_rate", "respiratory_rate", "spo2"}


def _ctx(age):
    return PatientContext("p", age)


def _smp(hr=None, rr=None, sp=None):
    return Sample(timestamp=T0, channels={"heart_rate": hr, "respiratory_rate": rr, "spo2": sp})


def test_rule_flags_low_spo2_hardest():
    r = PediatricVitalsRule()
    assert r.evaluate(_smp(sp=85.0), _ctx(2.0)) == pytest.approx(0.5)


def test_rule_age_dependent_hr_limit():
    r = PediatricVitalsRule()
    # 150 bpm: under-1 limit is 160 (no flag), over-1 limit is 140 (flag)
    assert r.evaluate(_smp(hr=150.0), _ctx(0.5)) == 0.0
    assert r.evaluate(_smp(hr=150.0), _ctx(3.0)) == pytest.approx(0.3)


def test_rule_clamped_at_one():
    r = PediatricVitalsRule()
    score = r.evaluate(_smp(hr=200.0, rr=200.0, sp=50.0), _ctx(3.0))
    assert score == 1.0


def test_rule_none_safe():
    assert PediatricVitalsRule().evaluate(_smp(), _ctx(2.0)) == 0.0


# ---------------- HeraldPipeline ----------------

def _stream(age, deteriorate, n=40, seed=0):
    rng = random.Random(seed)
    b = age_baselines(age)
    onset = int(n * 0.5)
    snaps = []
    for i in range(n):
        ts = T0 + timedelta(seconds=30 * i)
        hr, rr, sp = b["hr"], b["rr"], b["spo2"]
        if deteriorate and i >= onset:
            p = (i - onset) / (n - onset)
            hr *= 1 + 0.6 * p
            rr *= 1 + 0.9 * p
            sp -= 20 * p
        hr += rng.gauss(0, 1.0)
        rr += rng.gauss(0, 0.6)
        sp += rng.gauss(0, 0.4)
        snaps.append(VitalSnapshot(timestamp=ts, heart_rate=hr, respiratory_rate=rr, spo2=min(100.0, sp)))
    return snaps


def test_pipeline_output_keys_and_bounds():
    pipe = HeraldPipeline()
    ctx = _ctx(2.0)
    out = None
    for s in _stream(2.0, deteriorate=False):
        out = pipe.process("p", s, ctx)
    assert out["status"] == "ok"
    assert 0.0 <= out["risk"] <= 1.0
    assert "alarm" in out and "contributing" in out


def test_pipeline_audit_verifies():
    pipe = HeraldPipeline()
    ctx = _ctx(2.0)
    for s in _stream(2.0, deteriorate=False):
        pipe.process("p", s, ctx)
    assert pipe.audit.verify() is True


def test_stable_patient_does_not_alarm():
    pipe = HeraldPipeline()
    ctx = _ctx(2.0)
    alarmed = False
    for s in _stream(2.0, deteriorate=False, seed=1):
        out = pipe.process("p", s, ctx)
        alarmed = alarmed or out.get("alarm", False)
    assert alarmed is False


def test_deteriorating_patient_eventually_alarms():
    pipe = HeraldPipeline()
    ctx = _ctx(2.0)
    alarmed = False
    for s in _stream(2.0, deteriorate=True, seed=2):
        out = pipe.process("p", s, ctx)
        alarmed = alarmed or out.get("alarm", False)
    assert alarmed is True


def test_pipeline_deterministic():
    a, b = HeraldPipeline(), HeraldPipeline()
    ctx = _ctx(2.0)
    seq = _stream(2.0, deteriorate=True, seed=3)
    ra = [a.process("p", s, ctx).get("risk") for s in seq]
    rb = [b.process("p", s, ctx).get("risk") for s in seq]
    assert ra == rb


# ---------------- full-harness regression ----------------

def test_validation_harness_separates_populations():
    # the real end-to-end check: the published harness must still show high
    # sensitivity at its balanced operating point on the synthetic cohort.
    import validate
    headline = validate.run()
    assert headline["sens"] >= 0.9
    assert headline["spec"] >= 0.6
    assert headline["lead"] > 0.0
