"""Tests for EscalationPolicy — the alarm debounce (hysteresis + dwell)."""

import pytest

from dynamics_core import EscalationPolicy


def _feed(policy, key, seq):
    return [policy.update(key, r)["alarm"] for r in seq]


def test_single_spike_does_not_alarm():
    p = EscalationPolicy(raise_threshold=0.55, raise_dwell=2)
    # one tick above, then back down — dwell of 2 never satisfied
    assert _feed(p, "k", [0.9, 0.1, 0.1]) == [False, False, False]


def test_raises_only_after_dwell():
    p = EscalationPolicy(raise_threshold=0.55, raise_dwell=3)
    assert _feed(p, "k", [0.6, 0.6, 0.6]) == [False, False, True]


def test_hysteresis_holds_through_band():
    p = EscalationPolicy(raise_threshold=0.55, clear_threshold=0.40, raise_dwell=2, clear_dwell=3)
    # raise, then sit inside the [0.40, 0.55] band — alarm must persist
    alarms = _feed(p, "k", [0.6, 0.62, 0.5, 0.45, 0.5])
    assert alarms == [False, True, True, True, True]


def test_clears_only_after_clear_dwell_below_clear_threshold():
    p = EscalationPolicy(raise_threshold=0.55, clear_threshold=0.40, raise_dwell=2, clear_dwell=3)
    alarms = _feed(p, "k", [0.6, 0.62, 0.35, 0.35, 0.35])
    #                       above  raise  b=1   b=2    b=3->clear
    assert alarms == [False, True, True, True, False]


def test_band_does_not_accumulate_clear():
    # dipping into the band must NOT count toward clearing
    p = EscalationPolicy(raise_threshold=0.55, clear_threshold=0.40, raise_dwell=2, clear_dwell=2)
    alarms = _feed(p, "k", [0.6, 0.62, 0.45, 0.45, 0.45])  # all in band after raise
    assert alarms == [False, True, True, True, True]


def test_per_key_isolation():
    p = EscalationPolicy(raise_threshold=0.55, raise_dwell=2)
    p.update("a", 0.9)
    p.update("a", 0.9)                         # a alarms
    p.update("b", 0.9)                         # b only one tick
    assert p.state("a") is True and p.state("b") is False


def test_reset_clears_state():
    p = EscalationPolicy(raise_threshold=0.55, raise_dwell=1)
    p.update("k", 0.9)
    assert p.state("k") is True
    p.reset("k")
    assert p.state("k") is False


def test_changed_flag_marks_transitions_only():
    p = EscalationPolicy(raise_threshold=0.55, clear_threshold=0.40, raise_dwell=1, clear_dwell=1)
    assert p.update("k", 0.9)["changed"] is True     # raise edge
    assert p.update("k", 0.9)["changed"] is False    # already alarmed
    assert p.update("k", 0.1)["changed"] is True     # clear edge
    assert p.update("k", 0.1)["changed"] is False    # already clear


def test_invalid_band_rejected():
    with pytest.raises(ValueError):
        EscalationPolicy(raise_threshold=0.4, clear_threshold=0.6)


def test_invalid_dwell_rejected():
    with pytest.raises(ValueError):
        EscalationPolicy(raise_dwell=0)
