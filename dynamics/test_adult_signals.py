"""Tests for the optional adult signals (SBP, temperature), the optional-channel
rule in the engine, and the corrected lead-time measure."""

import os
import tempfile
from datetime import datetime, timedelta, timezone

import pytest

from adult_config import (
    AdultContext, AdultICUPipeline, AdultSepsisRule, SIGNAL_SETS,
)
from dynamics_core import ChannelSpec, Detector, Sample, TemporalEngine
from eval_physionet import warning_lead
from physionet_loader import load_psv, write_synthetic_psv

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
CTX = AdultContext("s1", 60.0)


def _sample(**ch):
    return Sample(timestamp=T0, channels=ch)


# ---------------- rule ----------------

def test_base_rule_ignores_new_signals():
    rule = AdultSepsisRule()
    s = _sample(heart_rate=80.0, respiratory_rate=16.0, spo2=97.0, sbp=80.0, temperature=40.0)
    assert rule.evaluate(s, CTX) == 0.0


def test_sbp_boundary_is_at_or_below_100():
    rule = AdultSepsisRule(("sbp",))
    base = dict(heart_rate=80.0, respiratory_rate=16.0, spo2=97.0)
    assert rule.evaluate(_sample(**base, sbp=100.0), CTX) == 0.25
    assert rule.evaluate(_sample(**base, sbp=100.1), CTX) == 0.0
    assert rule.evaluate(_sample(**base, sbp=None), CTX) == 0.0


def test_temperature_boundary_is_above_38c():
    rule = AdultSepsisRule(("temperature",))
    base = dict(heart_rate=80.0, respiratory_rate=16.0, spo2=97.0)
    assert rule.evaluate(_sample(**base, temperature=38.0), CTX) == 0.0
    assert rule.evaluate(_sample(**base, temperature=38.1), CTX) == 0.25


def test_rule_score_is_capped_at_one():
    rule = AdultSepsisRule(("sbp", "temperature"))
    s = _sample(heart_rate=120.0, respiratory_rate=30.0, spo2=85.0, sbp=80.0, temperature=39.5)
    assert rule.evaluate(s, CTX) == 1.0


def test_unknown_signal_is_refused():
    with pytest.raises(ValueError):
        AdultSepsisRule(("lactate",))
    with pytest.raises(ValueError):
        AdultICUPipeline(extra_signals=("lactate",))


def test_signal_sets_add_one_signal_each():
    assert SIGNAL_SETS["base"] == ()
    assert SIGNAL_SETS["sbp"] == ("sbp",)
    assert SIGNAL_SETS["sbp_temp"] == ("sbp", "temperature")


# ---------------- engine: optional channels ----------------

def test_optional_channel_never_blocks_scoring():
    eng = TemporalEngine(["hr"], window_seconds=6 * 3600, optional_names=["temp"])
    for h in range(5):
        eng.ingest("k", Sample(T0 + timedelta(hours=h), {"hr": 80.0 + h, "temp": None}))
    res = eng.extract("k")
    assert res.status == "OK"
    assert "temp_momentum" not in res.features


def test_required_channel_still_blocks_scoring():
    eng = TemporalEngine(["hr", "rr"], window_seconds=6 * 3600)
    for h in range(5):
        eng.ingest("k", Sample(T0 + timedelta(hours=h), {"hr": 80.0, "rr": None}))
    assert eng.extract("k").status == "INSUFFICIENT_DATA"


def test_detector_needs_a_required_channel():
    with pytest.raises(ValueError):
        Detector(specs=[ChannelSpec("x", 0, 1, 0.1, required=False)],
                 baselines_fn=lambda c: {"x": 0.5}, rules=[])


def test_sparse_temperature_does_not_reduce_scored_hours():
    hours = 12
    def run(extra):
        pipe = AdultICUPipeline(extra_signals=extra)
        scored = 0
        for h in range(hours):
            ch = {"heart_rate": 80.0, "respiratory_rate": 16.0, "spo2": 97.0,
                  "sbp": 120.0, "temperature": 37.0 if h % 5 == 0 else None}
            out = pipe.process("k", Sample(T0 + timedelta(hours=h), ch), CTX)
            scored += out.get("status") == "ok"
        return scored
    assert run(("sbp", "temperature")) == run(())


def test_base_pipeline_unchanged_by_extra_channels_in_data():
    def risks(include_extra):
        pipe = AdultICUPipeline()
        out = []
        for h in range(10):
            ch = {"heart_rate": 85.0 + 3 * h, "respiratory_rate": 17.0 + h, "spo2": 96.0 - 0.5 * h}
            if include_extra:
                ch.update(sbp=110.0 - 3 * h, temperature=37.5 + 0.1 * h)
            out.append(pipe.process("k", Sample(T0 + timedelta(hours=h), ch), CTX).get("risk"))
        return out
    assert risks(True) == risks(False)


# ---------------- loader ----------------

def test_loader_reads_sbp_and_temperature():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "p1.psv")
    write_synthetic_psv(p, [{"HR": 90, "O2Sat": 96, "Resp": 18, "SBP": 99, "Temp": 38.4}], age=70)
    subj = load_psv(p)
    ch = subj.samples[0].channels
    assert ch["sbp"] == 99.0 and ch["temperature"] == 38.4


def test_loader_skips_damaged_rows():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "p2.psv")
    write_synthetic_psv(p, [{"HR": 90}, {"HR": 91}], age=70)
    with open(p, "a") as f:
        f.write("1|2|3\n")
    subj = load_psv(p)
    assert len(subj.samples) == 2


# ---------------- lead time ----------------

def test_lead_counts_from_last_alarm_run_not_first_crossing():
    # alarm at hours 2-4, off 5-7, on again 8-10; label at hour 10.
    trace = [(h, 0.9 if (2 <= h <= 4 or 8 <= h <= 12) else 0.1) for h in range(13)]
    lead, on = warning_lead(trace, 0.7, onset=10)
    assert lead == 16 - 8          # old method would have said 16 - 2 = 14
    assert on is True


def test_lead_when_alarm_ended_before_label():
    trace = [(h, 0.9 if 3 <= h <= 5 else 0.1) for h in range(12)]
    lead, on = warning_lead(trace, 0.7, onset=9)
    assert lead == 15 - 3 and on is False


def test_no_alarm_by_label_hour_is_a_miss():
    trace = [(h, 0.9 if h >= 9 else 0.1) for h in range(12)]
    assert warning_lead(trace, 0.7, onset=8) is None
