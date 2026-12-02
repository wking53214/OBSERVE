"""
herald.py — clinical deterioration detector.

This is OBSERVE as a *thin clinical configuration* of the generic Detector in
dynamics_core. The plumbing that used to live here — artifact suppression,
trend windows, Kalman smoothing, deviation-energy fusion, calibration, drift,
audit — moved into dynamics_core where it is written and tested once and reused.

What remains here is the only thing that is actually clinical:

    * which channels exist and their physical bounds   (CLINICAL_CHANNELS)
    * age-appropriate baselines                        (age_baselines / clinical_baselines)
    * the pediatric threshold rules                    (PediatricVitalsRule)

That separation is the honest version of "platform": the clinical knowledge is
small and visible, the reusable machinery is elsewhere. A different domain would
write its own equivalent of THIS file — its own channels, baselines, and rules —
and reuse the same Detector. It would not, and must not, be a hollow copy with
invented thresholds.

What was deliberately dropped (and stays dropped): the DWT/Kuramoto/Rosenstein
"chaos engine" and the particle filter. They added runtime cost, fragile optional
dependencies, and stochasticity that muddies a reproducible number. They can
return later as a clearly-labelled research add-on — they do not belong in the
number you show a clinician.

The public surface (VitalSnapshot, PatientContext, age_baselines, HeraldPipeline)
is unchanged, so existing callers and the validation harness keep working.
Deterministic and seedless on the hot path; the validation number is reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

from dynamics_core import (
    ChannelSpec,
    Detector,
    EscalationPolicy,
    ExpertModule,
    RiskSignal,  # noqa: F401  re-exported for callers that used herald.RiskSignal
    Sample,
)


# ============================================================
# DOMAIN MODELS (clinical)
# ============================================================

@dataclass
class VitalSnapshot:
    timestamp: datetime
    heart_rate: Optional[float]
    respiratory_rate: Optional[float]
    spo2: Optional[float]
    temperature: Optional[float] = None
    artifact_suppressed: bool = False


@dataclass
class PatientContext:
    patient_id: str
    age_years: float


def age_baselines(age_years: float) -> Dict[str, float]:
    """Age-appropriate central tendencies (hr, rr, spo2)."""
    if age_years < 1.0:
        return {"hr": 120.0, "rr": 35.0, "spo2": 99.0}
    if age_years < 5.0:
        return {"hr": 100.0, "rr": 26.0, "spo2": 99.0}
    return {"hr": 80.0, "rr": 18.0, "spo2": 99.0}


def clinical_baselines(ctx: PatientContext) -> Dict[str, float]:
    """Adapt age_baselines into channel-named baselines the Detector expects."""
    b = age_baselines(ctx.age_years)
    return {"heart_rate": b["hr"], "respiratory_rate": b["rr"], "spo2": b["spo2"]}


# ============================================================
# CLINICAL CHANNEL DEFINITIONS
# ============================================================
# These encode the clinical knowledge of each signal: impossible bounds, minimum
# plausible spread, which direction is dangerous, and how heavily level vs.
# rate-of-change should count. The numbers reproduce the original OBSERVE tuning:
#   SpO2 is weighted hardest and its dangerous direction is DOWN; HR and RR are
#   weighted equally and their dangerous direction is UP.

CLINICAL_CHANNELS: List[ChannelSpec] = [
    ChannelSpec(
        name="heart_rate",
        hard_low=20.0, hard_high=300.0, mad_floor=2.0,
        adverse_direction=+1,
        deviation_weight=2.0, momentum_weight=1.5, momentum_scale=10.0,
    ),
    ChannelSpec(
        name="respiratory_rate",
        hard_low=4.0, hard_high=120.0, mad_floor=1.5,
        adverse_direction=+1,
        deviation_weight=2.0, momentum_weight=1.5, momentum_scale=5.0,
    ),
    ChannelSpec(
        name="spo2",
        hard_low=50.0, hard_high=100.0, mad_floor=1.0,
        adverse_direction=-1,   # LOW SpO2 is the dangerous direction
        deviation_weight=4.0, momentum_weight=3.0, momentum_scale=2.0,
    ),
]


# ============================================================
# CLINICAL EXPERT RULES
# ============================================================

class PediatricVitalsRule:
    """Plain, age-banded threshold rules. Returns a 0..1 contribution."""

    def evaluate(self, sample: Sample, context: PatientContext) -> float:
        hr = sample.channels.get("heart_rate")
        rr = sample.channels.get("respiratory_rate")
        sp = sample.channels.get("spo2")

        score = 0.0
        hr_limit = 160.0 if context.age_years < 1.0 else 140.0
        rr_limit = 60.0 if context.age_years < 1.0 else 40.0
        if hr is not None and hr > hr_limit:
            score += 0.3
        if rr is not None and rr > rr_limit:
            score += 0.2
        if sp is not None and sp < 92.0:
            score += 0.5
        return min(1.0, score)


# ============================================================
# PIPELINE (clinical instantiation of the generic Detector)
# ============================================================

class HeraldPipeline:
    """Clinical wrapper: converts VitalSnapshot -> generic Sample, runs the
    shared Detector configured with clinical channels, baselines, and rules.

    Public behaviour (process() inputs/outputs, .audit) is unchanged from the
    original so the validation harness and any existing callers keep working."""

    def __init__(
        self,
        experts: Optional[List[ExpertModule]] = None,
        *,
        raise_threshold: float = 0.55,
        clear_threshold: float = 0.40,
        raise_dwell: int = 2,
        clear_dwell: int = 3,
    ):
        self._detector = Detector(
            specs=CLINICAL_CHANNELS,
            baselines_fn=clinical_baselines,
            rules=list(experts) if experts is not None else [PediatricVitalsRule()],
            escalation=EscalationPolicy(
                raise_threshold=raise_threshold,
                clear_threshold=clear_threshold,
                raise_dwell=raise_dwell,
                clear_dwell=clear_dwell,
            ),
            actor="herald_pipeline",
        )
        # expose the same audit handle the original surfaced
        self.audit = self._detector.audit

    def process(self, pid: str, snap: VitalSnapshot, ctx: PatientContext) -> Dict[str, object]:
        sample = Sample(
            timestamp=snap.timestamp,
            channels={
                "heart_rate": snap.heart_rate,
                "respiratory_rate": snap.respiratory_rate,
                "spo2": snap.spo2,
            },
        )
        out = self._detector.process(pid, sample, ctx)
        # keep the original key name for callers that read patient_id
        if "key" in out:
            out["patient_id"] = out["key"]
        return out
