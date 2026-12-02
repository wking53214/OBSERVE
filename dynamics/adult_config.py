"""
adult_config.py — an adult-ICU configuration of the SAME Detector.

This exists to validate the architecture on the PhysioNet/CinC 2019 sepsis data,
which is adult ICU, hourly. It is the proof that "different domain" means a thin
config file, not a rewrite: the machinery (artifact suppression, trend windows,
Kalman smoothing, deviation-energy + rule fusion, calibration, drift, debounce,
audit) is reused untouched from dynamics_core. Only three things change — channel
physics, baselines, and the rule — plus the trend window, because the data is
sampled hourly instead of every 30 seconds.

HONESTY: the thresholds and baselines below are adult resting-normal values and
loose SIRS/qSOFA-style flags. They are reasonable operating-point choices for a
first real-data run; they are NOT clinically tuned and this is NOT a validated
adult sepsis tool. The point of running on PhysioNet is to show the engine
separates real septic from non-septic trajectories with real lead time — i.e.
that the architecture works on real physiology — not to ship an adult product.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from dynamics_core import (
    ChannelSpec, Detector, EscalationPolicy, ExpertModule, Sample,
)


@dataclass
class AdultContext:
    subject_id: str
    age_years: float


def adult_baselines(ctx: AdultContext) -> Dict[str, float]:
    """Adult resting-normal central tendencies. Held roughly constant across
    adult age; elderly differences are not modelled here (and that limitation is
    stated, not hidden)."""
    return {
        "heart_rate": 75.0,
        "respiratory_rate": 16.0,
        "spo2": 97.0,
        "sbp": 120.0,          # systolic blood pressure, mmHg
        "temperature": 37.0,   # degrees Celsius (PhysioNet records Celsius)
    }


# Hourly-appropriate channel specs. momentum_scale is much smaller than the
# pediatric/30s config because per-minute rate-of-change over hourly samples is
# tiny; deviation-from-baseline and the rule carry most of the signal here.
ADULT_CHANNELS: List[ChannelSpec] = [
    ChannelSpec("heart_rate", 20.0, 300.0, mad_floor=2.0, adverse_direction=+1,
                deviation_weight=2.0, momentum_weight=1.0, momentum_scale=0.10),
    ChannelSpec("respiratory_rate", 4.0, 120.0, mad_floor=1.5, adverse_direction=+1,
                deviation_weight=2.0, momentum_weight=1.0, momentum_scale=0.05),
    ChannelSpec("spo2", 50.0, 100.0, mad_floor=1.0, adverse_direction=-1,
                deviation_weight=4.0, momentum_weight=1.5, momentum_scale=0.02),
]


# Optional extra signals, added one at a time so each one's effect on the
# real-data result can be measured on its own (owner decision, Nov 2026).
# These specs are PROVISIONAL starting values, not tuned on real data.
EXTRA_CHANNELS: Dict[str, ChannelSpec] = {
    # qSOFA: systolic blood pressure at or below 100 mmHg. LOW is dangerous.
    "sbp": ChannelSpec("sbp", 40.0, 300.0, mad_floor=3.0, adverse_direction=-1,
                       deviation_weight=2.0, momentum_weight=1.0, momentum_scale=0.10,
                       required=False),
    # SIRS: temperature above 100.4 F (38.0 C). Only fever is modelled, matching
    # the clinician-supplied criterion; low temperature is not flagged here.
    "temperature": ChannelSpec("temperature", 30.0, 45.0, mad_floor=0.2, adverse_direction=+1,
                               deviation_weight=2.0, momentum_weight=0.5, momentum_scale=0.01,
                               required=False),
}
# Both extras are optional channels: when a reading is missing they add no
# evidence and never stop the detector from scoring. (Temperature in particular
# is charted only every few hours in the real data.) A missing reading is not
# carried forward; that is a known limit of this first version.

# Named signal sets the evaluation compares side by side. "base" is the
# original three-vital detector and stays the default until the owner adopts
# another set after seeing real-data results.
SIGNAL_SETS: Dict[str, tuple] = {
    "base": (),
    "sbp": ("sbp",),
    "sbp_temp": ("sbp", "temperature"),
}

SBP_THRESHOLD_MMHG = 100.0     # qSOFA: SBP <= 100 counts
TEMP_THRESHOLD_C = 38.0        # SIRS: Temp > 100.4 F (38.0 C) counts


class AdultSepsisRule:
    """Real SIRS criteria from clinical domain expert (sister-in-law).
    HR>90, RR>20, SpO2<92. Weights reflect severity: hypoxia (0.5) > tachycardia (0.25) = tachypnea (0.25).

    Optional extras (off unless named in extra_signals):
      sbp         -> SBP <= 100 mmHg adds 0.25 (qSOFA)
      temperature -> Temp > 38.0 C adds 0.25 (SIRS)
    With no extras the rule behaves exactly as before."""

    def __init__(self, extra_signals: tuple = ()):
        unknown = set(extra_signals) - set(EXTRA_CHANNELS)
        if unknown:
            raise ValueError(f"unknown extra signal(s): {sorted(unknown)}")
        self.extra_signals = tuple(extra_signals)

    def evaluate(self, sample: Sample, context: AdultContext) -> float:
        hr = sample.channels.get("heart_rate")
        rr = sample.channels.get("respiratory_rate")
        sp = sample.channels.get("spo2")
        score = 0.0
        if hr is not None and hr > 90.0:
            score += 0.25
        if rr is not None and rr > 20.0:
            score += 0.25
        if sp is not None and sp < 92.0:
            score += 0.5
        if "sbp" in self.extra_signals:
            sbp = sample.channels.get("sbp")
            if sbp is not None and sbp <= SBP_THRESHOLD_MMHG:
                score += 0.25
        if "temperature" in self.extra_signals:
            temp = sample.channels.get("temperature")
            if temp is not None and temp > TEMP_THRESHOLD_C:
                score += 0.25
        return min(1.0, score)


# six-hour trend window so the hourly samples actually fill it (>= 3 points)
_SIX_HOURS_S = 6 * 3600


class AdultICUPipeline:
    """Adult-ICU instance of the Detector. Same public shape as HeraldPipeline:
    process(key, sample, ctx) -> dict, and a .audit handle."""

    def __init__(
        self,
        experts: Optional[List[ExpertModule]] = None,
        *,
        raise_threshold: float = 0.55,
        clear_threshold: float = 0.40,
        raise_dwell: int = 2,
        clear_dwell: int = 3,
        extra_signals: tuple = (),
    ):
        rule = AdultSepsisRule(extra_signals)   # validates the names
        specs = list(ADULT_CHANNELS) + [EXTRA_CHANNELS[n] for n in rule.extra_signals]
        self.extra_signals = rule.extra_signals
        self._detector = Detector(
            specs=specs,
            baselines_fn=adult_baselines,
            rules=list(experts) if experts is not None else [rule],
            escalation=EscalationPolicy(
                raise_threshold=raise_threshold,
                clear_threshold=clear_threshold,
                raise_dwell=raise_dwell,
                clear_dwell=clear_dwell,
            ),
            window_seconds=_SIX_HOURS_S,
            actor="adult_icu_pipeline",
        )
        self.audit = self._detector.audit

    def process(self, key: str, sample: Sample, ctx: AdultContext) -> Dict[str, object]:
        return self._detector.process(key, sample, ctx)
