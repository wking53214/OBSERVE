"""
dynamics_core.py — the shared substrate.

Two layers live here.

LAYER 1 — primitives (unchanged in spirit from the honest rewrite):
    1. DeviationEnergy   — weighted squared distance from a baseline.
    2. RegimeClassifier  — one normalized, hysteresis-damped state classifier.
    3. AuditLedger       — one hash-chained, append-only, tamper-evident log.

LAYER 2 — the generic detector pipeline:
    A domain-agnostic streaming risk detector: artifact suppression -> windowed
    trend extraction -> Kalman smoothing -> deviation-energy + rule fusion ->
    calibration -> drift -> audit. herald.py is now nothing but a *clinical
    configuration* of this pipeline.

WHAT THE GENERIC LAYER DOES AND DOES NOT BUY YOU (read this before reusing it):
    It removes duplication. The hard, fiddly, easy-to-get-wrong plumbing
    (robust artifact gating, slope/momentum estimation, deterministic smoothing,
    hash-chained audit) is written and tested once. A second domain supplies
    three things: channel specs, a baselines function, and rule modules.

    It does NOT supply domain expertise. The channel specs, baselines, and rules
    ARE the domain knowledge. A new domain is only as good as the person who
    knows that domain writing those three pieces. A populated pipeline with
    made-up thresholds is not a product; it is a demo that lies. Don't ship one.

Design rule for this module: names describe function, docstrings state limits
honestly, and nothing claims rigor it does not have.
"""

from __future__ import annotations

import json
import math
import hashlib
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any, Callable, Deque, Dict, List, Mapping, Optional, Protocol, runtime_checkable,
)

import numpy as np


# ============================================================
# LAYER 1.1 — DEVIATION ENERGY
# ============================================================

@dataclass(frozen=True)
class DeviationEnergy:
    """
    V = sum_i  w_i * (x_i - b_i)^2

    A positive-definite, weighted distance from a baseline. Useful as a single
    scalar "how far from normal is this state" heuristic.

    HONEST FRAMING (this matters): this is NOT a Lyapunov function in the
    control-theoretic sense. We make no claim that V decreases along the system's
    dynamics — there is no V_dot < 0 certificate here. Calling a weighted
    deviation score a "Lyapunov stability classifier" implies a guarantee that
    does not exist. Call it what it is: a calibrated deviation score.
    """

    weights: Dict[str, float]

    def energy(
        self,
        baseline: Mapping[str, float],
        current: Mapping[str, float],
        breakdown: bool = False,
    ):
        terms: Dict[str, float] = {}
        for key, w in self.weights.items():
            delta = float(current.get(key, 0.0)) - float(baseline.get(key, 0.0))
            terms[key] = max(w, 0.0) * (delta * delta)
        total = float(sum(terms.values()))
        return (total, terms) if breakdown else total

    @staticmethod
    def classify(energy: float, stable: float = 1e-4, marginal: float = 1e-2) -> str:
        """Threshold a scalar into stable / marginal / unstable. Just thresholding."""
        if energy <= stable:
            return "stable"
        if energy <= marginal:
            return "marginal"
        return "unstable"

    def calibrate(
        self,
        baseline: Mapping[str, float],
        normal_samples: List[Mapping[str, float]],
        target_energy: float = 1e-3,
    ) -> "DeviationEnergy":
        """
        Rescale weights so a *typical normal* sample lands near `target_energy`,
        with each feature contributing roughly equally.

        This is calibration against a known-normal population. It is NOT training
        a stability certificate, and it is honest about that.
        """
        if not normal_samples:
            return self
        n_keys = max(1, len(self.weights))
        new_weights: Dict[str, float] = {}
        for key in self.weights:
            sq = [
                (float(s.get(key, 0.0)) - float(baseline.get(key, 0.0))) ** 2
                for s in normal_samples
            ]
            mean_sq = sum(sq) / len(sq)
            new_weights[key] = (target_energy / n_keys) / mean_sq if mean_sq > 1e-12 else 0.0
        return DeviationEnergy(weights=new_weights)


# ============================================================
# LAYER 1.2 — REGIME CLASSIFIER
# ============================================================

@dataclass(frozen=True)
class RegimeProfile:
    scores: Dict[str, float]
    regime: str
    confidence: float
    entropy: float


class RegimeClassifier:
    """
    One classifier for every domain. The domain supplies a scoring map
    {state_name -> fn(metrics) -> non-negative score}. We normalize to a
    distribution, take the dominant state, report Shannon entropy as a
    confidence-spread signal, and apply hysteresis so noise near a boundary
    does not cause the regime to flip-flop every step.
    """

    def __init__(
        self,
        scorers: Dict[str, Callable[[Mapping[str, float]], float]],
        hysteresis: float = 0.12,
        default_state: str = "stable",
    ):
        if not scorers:
            raise ValueError("RegimeClassifier needs at least one scorer.")
        self.scorers = scorers
        self.hysteresis = hysteresis
        self.default_state = default_state if default_state in scorers else next(iter(scorers))

    def classify(
        self,
        metrics: Mapping[str, float],
        previous: Optional[str] = None,
    ) -> RegimeProfile:
        raw = {name: max(0.0, float(fn(metrics))) for name, fn in self.scorers.items()}
        total = sum(raw.values())

        if total <= 0.0:
            scores = {k: (1.0 if k == self.default_state else 0.0) for k in raw}
            return RegimeProfile(scores=scores, regime=self.default_state, confidence=1.0, entropy=0.0)

        scores = {k: v / total for k, v in raw.items()}
        dominant = max(scores, key=scores.get)
        confidence = scores[dominant]

        if previous and previous in scores and dominant != previous:
            if scores[dominant] - scores[previous] < self.hysteresis:
                dominant, confidence = previous, scores[previous]

        entropy = -sum(p * math.log(p) for p in scores.values() if p > 0.0)
        return RegimeProfile(
            scores={k: round(v, 4) for k, v in scores.items()},
            regime=dominant,
            confidence=round(confidence, 4),
            entropy=round(entropy, 4),
        )


# ============================================================
# LAYER 1.3 — AUDIT LEDGER
# ============================================================

def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _entry_body(position: int, timestamp: str, actor: str, action: str, payload: Dict) -> str:
    return _canonical(
        {"position": position, "timestamp": timestamp, "actor": actor, "action": action, "payload": payload}
    )


@dataclass
class LedgerEntry:
    position: int
    timestamp: str
    actor: str
    action: str
    payload: Dict[str, Any]
    entry_hash: str = ""

    def seal(self) -> None:
        body = _entry_body(self.position, self.timestamp, self.actor, self.action, self.payload)
        self.entry_hash = hashlib.sha256(body.encode()).hexdigest()


class AuditLedger:
    """
    One hash-chained, append-only ledger.

    HONEST FRAMING: this is tamper-EVIDENT, not tamper-PROOF. `verify()` detects
    any edit to a sealed entry or any break in the chain. It does NOT stop an
    attacker who can rewrite the entire log and recompute every hash from forging
    a consistent history. If you need that, anchor the tip hash somewhere you do
    not control (a notary, a timestamping service, a chain). Don't oversell it.
    Thread-safe.
    """

    GENESIS = hashlib.sha256(b"genesis").hexdigest()

    def __init__(self) -> None:
        self._entries: List[LedgerEntry] = []
        self._tip: str = self.GENESIS
        self._lock = threading.Lock()

    def append(self, actor: str, action: str, payload: Dict[str, Any]) -> LedgerEntry:
        with self._lock:
            entry = LedgerEntry(
                position=len(self._entries),
                timestamp=datetime.now(timezone.utc).isoformat(),
                actor=actor,
                action=action,
                payload=dict(payload),
            )
            entry.seal()
            self._tip = hashlib.sha256(f"{self._tip}:{entry.entry_hash}".encode()).hexdigest()
            self._entries.append(entry)
            return entry

    def verify(self) -> bool:
        with self._lock:
            tip = self.GENESIS
            for e in self._entries:
                recomputed = hashlib.sha256(
                    _entry_body(e.position, e.timestamp, e.actor, e.action, e.payload).encode()
                ).hexdigest()
                if recomputed != e.entry_hash:
                    return False
                tip = hashlib.sha256(f"{tip}:{e.entry_hash}".encode()).hexdigest()
            return tip == self._tip

    def replay(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {"position": e.position, "actor": e.actor, "action": e.action, "payload": e.payload}
                for e in self._entries
            ]

    @property
    def tip(self) -> str:
        return self._tip

    def __len__(self) -> int:
        return len(self._entries)


# ============================================================
# LAYER 2.0 — GENERIC DETECTOR: SHARED TYPES
# ============================================================

@dataclass
class Sample:
    """A timestamped reading of named channels. Domain-neutral.

    A domain adapter converts its native snapshot (vitals, telemetry, sensor
    frame, ...) into this. `channels` maps channel-name -> value or None
    (None = missing/unavailable for this tick)."""
    timestamp: datetime
    channels: Dict[str, Optional[float]]
    artifact_suppressed: bool = False


@dataclass(frozen=True)
class ChannelSpec:
    """Everything the generic pipeline needs to know about one channel.

    This is where a domain encodes its knowledge of a signal:
      * hard_low/hard_high  — physiologically/physically impossible bounds.
      * mad_floor           — minimum plausible spread; stops the robust spike
                              gate from firing on sub-unit wiggle when values
                              cluster (e.g. SpO2 pinned near 100).
      * adverse_direction   — +1 if HIGH is the dangerous direction, -1 if LOW is.
      * deviation_weight /  — relative importance of this channel's level and
        momentum_weight        rate-of-change in the fused energy term.
      * momentum_scale      — fixed divisor turning raw rate-of-change into a
                              dimensionless drive (bigger = this channel has to
                              move more before it counts).
      * required            — True (default): the detector waits until this
                              channel has enough points before scoring. False:
                              a sparsely charted channel (e.g. temperature) adds
                              evidence when present but never blocks scoring.
    """
    name: str
    hard_low: float
    hard_high: float
    mad_floor: float
    adverse_direction: int = 1
    deviation_weight: float = 1.0
    momentum_weight: float = 1.0
    momentum_scale: float = 1.0
    required: bool = True


@dataclass
class RiskSignal:
    score: float
    confidence: float
    contributing: Dict[str, float]
    energy: float
    timestamp: datetime


@runtime_checkable
class ExpertModule(Protocol):
    """A pluggable rule. Takes a (cleaned) Sample + arbitrary context object,
    returns a 0..1 contribution. Context is domain-defined (e.g. PatientContext)."""
    def evaluate(self, sample: Sample, context: Any) -> float: ...


# ============================================================
# LAYER 2.1 — ARTIFACT SUPPRESSOR (generic)
# ============================================================

class ArtifactSuppressor:
    """
    Flags implausible or transient-spike channel values so they don't poison the
    trend estimators. Two robust checks per channel:

      1. Hard range gate (from ChannelSpec).
      2. Spike gate: deviation from a short rolling median by more than k * MAD
         (median absolute deviation — robust to the very outliers we're hunting),
         with a per-channel MAD floor so clustered values don't make MAD collapse.

    A flagged channel is nulled and the Sample is marked artifact_suppressed.
    Keeps a tiny per-key history internally. Deterministic.
    """

    def __init__(self, specs: List[ChannelSpec], window: int = 8, k: float = 5.0):
        self.specs = {s.name: s for s in specs}
        self.window = window
        self.k = k
        self._hist: Dict[str, Dict[str, Deque[float]]] = defaultdict(
            lambda: {name: deque(maxlen=window) for name in self.specs}
        )

    @staticmethod
    def _mad(values: List[float], med: float) -> float:
        if not values:
            return 0.0
        return float(np.median([abs(v - med) for v in values]))

    def suppress(self, key: str, sample: Sample) -> Sample:
        hist = self._hist[key]
        cleaned: Dict[str, Optional[float]] = {}
        suppressed_any = False

        for name, spec in self.specs.items():
            value = sample.channels.get(name)
            if value is None:
                cleaned[name] = None
                continue

            is_artifact = not (spec.hard_low <= value <= spec.hard_high)

            buf = hist[name]
            if not is_artifact and len(buf) >= 4:
                med = float(np.median(buf))
                mad = max(self._mad(list(buf), med), spec.mad_floor)
                if abs(value - med) > self.k * mad:
                    is_artifact = True

            if is_artifact:
                cleaned[name] = None
                suppressed_any = True
            else:
                cleaned[name] = value
                buf.append(value)  # only trusted values update the baseline

        # carry through any channels not covered by a spec, untouched
        for name, value in sample.channels.items():
            if name not in cleaned:
                cleaned[name] = value

        return Sample(timestamp=sample.timestamp, channels=cleaned, artifact_suppressed=suppressed_any)


# ============================================================
# LAYER 2.2 — TEMPORAL FEATURES (generic)
# ============================================================

@dataclass
class FeatureResult:
    status: str
    features: Dict[str, float] = field(default_factory=dict)


class TemporalEngine:
    """Sliding-window trend extraction over arbitrary channels:
    mean / last / slope / momentum per channel. Status is OK only when every
    required channel has enough points; otherwise INSUFFICIENT_DATA. Optional
    channels get features when they have enough points and are skipped (never
    blocking) when they do not."""

    def __init__(
        self,
        channel_names: List[str],
        window_seconds: int = 600,
        max_buffer: int = 500,
        optional_names: Optional[List[str]] = None,
    ):
        self.channel_names = list(channel_names)
        self.optional_names = [n for n in (optional_names or []) if n not in self.channel_names]
        self.window_seconds = window_seconds
        self.max_buffer = max_buffer
        self._buf: Dict[str, Deque[Sample]] = defaultdict(deque)

    def ingest(self, key: str, sample: Sample) -> None:
        dq = self._buf[key]
        dq.append(sample)
        cutoff = sample.timestamp.timestamp() - self.window_seconds
        while dq and (dq[0].timestamp.timestamp() < cutoff or len(dq) > self.max_buffer):
            dq.popleft()

    def extract(self, key: str) -> FeatureResult:
        dq = list(self._buf.get(key, deque()))
        if len(dq) < 4:
            return FeatureResult(status="INSUFFICIENT_DATA")

        feats: Dict[str, float] = {}

        def channel(name: str) -> bool:
            pts = [
                (s.timestamp.timestamp(), s.channels.get(name))
                for s in dq
                if s.channels.get(name) is not None
            ]
            if len(pts) < 3:
                return False
            t0 = pts[0][0]
            xs = [t - t0 for t, _ in pts]
            ys = [float(v) for _, v in pts]
            n = len(ys)
            mx, my = sum(xs) / n, sum(ys) / n
            num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
            den = sum((x - mx) ** 2 for x in xs)
            slope = num / den if den > 1e-8 else 0.0
            dt_min = max(1.0, (xs[-1] - xs[0])) / 60.0
            feats[f"{name}_mean"] = my
            feats[f"{name}_last"] = ys[-1]
            feats[f"{name}_slope"] = slope
            feats[f"{name}_momentum"] = (ys[-1] - ys[0]) / dt_min
            return True

        ok = all([channel(name) for name in self.channel_names])
        for name in self.optional_names:
            channel(name)
        return FeatureResult(status="OK" if ok else "INSUFFICIENT_DATA", features=feats)


# ============================================================
# LAYER 2.3 — STATE-SPACE SMOOTHER (generic, deterministic)
# ============================================================

class KalmanSmoother:
    """Denoises an n-dimensional momentum observation and returns the SMOOTHED
    vector. One honest job: smoothing. No hidden latent, no constant dead term.
    Deterministic."""

    def __init__(self, dim: int, q: float = 0.05, r: float = 0.5):
        self.dim = dim
        self.F = np.eye(dim)
        self.H = np.eye(dim)
        self.Q = np.eye(dim) * q
        self.R = np.eye(dim) * r
        self.x = np.zeros(dim)
        self.P = np.eye(dim)

    def step(self, obs: np.ndarray) -> np.ndarray:
        self.x = self.F @ self.x
        self.P = self.F @ self.P @ self.F.T + self.Q
        y = obs - (self.H @ self.x)
        S = self.H @ self.P @ self.H.T + self.R
        K = self.P @ self.H.T @ np.linalg.inv(S)
        self.x = self.x + K @ y
        self.P = (np.eye(self.dim) - K @ self.H) @ self.P
        return self.x.copy()


# ============================================================
# LAYER 2.4 — CALIBRATION + DRIFT (generic)
# ============================================================

class Calibrator:
    def __init__(self, gain: float = 6.0, midpoint: float = 0.5):
        self.gain = gain
        self.midpoint = midpoint

    def calibrate(self, score: float) -> float:
        s = max(0.0, min(1.0, score))
        return 1.0 / (1.0 + math.exp(-self.gain * (s - self.midpoint)))


class DriftDetector:
    def __init__(self, window: int = 50, activation: int = 10, center: float = 0.3, max_dev: float = 0.15):
        self.window, self.activation, self.center, self.max_dev = window, activation, center, max_dev
        self._hist: Deque[float] = deque(maxlen=window)

    def observe(self, score: float) -> None:
        self._hist.append(score)

    def active(self) -> bool:
        if len(self._hist) < self.activation:
            return False
        return abs(sum(self._hist) / len(self._hist) - self.center) > self.max_dev


# ============================================================
# LAYER 2.4b — ESCALATION POLICY (alarm debounce)
# ============================================================

@dataclass
class _AlarmState:
    alarmed: bool = False
    above: int = 0   # consecutive ticks at/above raise_threshold
    below: int = 0   # consecutive ticks at/below clear_threshold


class EscalationPolicy:
    """
    Debounces a 0..1 risk signal into a stable alarm state, per key.

    Two standard, separable mechanisms — both are here because a single bare
    threshold both flaps (noise crossing back and forth) AND fires on transient
    single-sample spikes, and those are different failure modes:

      * HYSTERESIS — raise at `raise_threshold`, clear only once risk falls to a
        strictly lower `clear_threshold`. The band between them is a hold zone:
        in it, the alarm keeps whatever state it already had. Kills flapping.

      * DWELL — require the raise condition to persist `raise_dwell` consecutive
        ticks before alarming, and the clear condition to persist `clear_dwell`
        ticks before clearing. Kills single-sample spikes (which the artifact
        suppressor mostly catches upstream, but defence in depth is cheap here).

    Stateful per key, so one policy instance debounces a whole ward without
    cross-patient leakage. Deterministic. This is the anti-alarm-fatigue layer;
    the thresholds and dwell counts are operating-point choices and should be set
    with the people who will answer the alarms, not guessed.
    """

    def __init__(
        self,
        raise_threshold: float = 0.55,
        clear_threshold: float = 0.40,
        raise_dwell: int = 2,
        clear_dwell: int = 3,
    ):
        if clear_threshold > raise_threshold:
            raise ValueError("clear_threshold must be <= raise_threshold (hysteresis band).")
        if raise_dwell < 1 or clear_dwell < 1:
            raise ValueError("dwell counts must be >= 1.")
        self.raise_threshold = raise_threshold
        self.clear_threshold = clear_threshold
        self.raise_dwell = raise_dwell
        self.clear_dwell = clear_dwell
        self._state: Dict[str, _AlarmState] = defaultdict(_AlarmState)

    def update(self, key: str, risk: float) -> Dict[str, Any]:
        st = self._state[key]

        if risk >= self.raise_threshold:
            st.above += 1
            st.below = 0
        elif risk <= self.clear_threshold:
            st.below += 1
            st.above = 0
        else:  # hold zone — accumulate neither; current state persists
            st.above = 0
            st.below = 0

        changed = False
        if not st.alarmed and st.above >= self.raise_dwell:
            st.alarmed = True
            changed = True
        elif st.alarmed and st.below >= self.clear_dwell:
            st.alarmed = False
            changed = True

        return {
            "alarm": st.alarmed,
            "changed": changed,
            "consecutive_above": st.above,
            "consecutive_below": st.below,
        }

    def state(self, key: str) -> bool:
        return self._state[key].alarmed

    def reset(self, key: str) -> None:
        self._state.pop(key, None)


# ============================================================
# LAYER 2.5 — DETECTOR (the generic pipeline)
# ============================================================

class Detector:
    """
    Domain-agnostic streaming risk detector.

    A domain configures it with:
      * specs        : List[ChannelSpec]                — the signals + their physics
      * baselines_fn : Callable[[context], {name: val}] — context-aware normals
      * rules        : List[ExpertModule]               — pluggable 0..1 rules

    Everything below the configuration is shared: suppression, trend extraction,
    smoothing, the zero-anchored deviation-energy + rule fusion, calibration,
    drift, and a hash-chained audit entry per evaluated tick.

    ZERO-ANCHORED by construction: a subject at baseline with flat trends and no
    rule trigger has evidence ~0 -> fused ~0 -> calibrated ~0.05. Risk only rises
    with actual adverse evidence.
    """

    def __init__(
        self,
        specs: List[ChannelSpec],
        baselines_fn: Callable[[Any], Mapping[str, float]],
        rules: List[ExpertModule],
        *,
        expert_coeff: float = 1.0,
        energy_coeff: float = 1.5,
        trend_coeff: float = 1.0,
        confidence: float = 0.85,
        enable_calibration: bool = True,
        enable_drift: bool = True,
        escalation: "Optional[EscalationPolicy]" = None,
        window_seconds: int = 600,
        max_buffer: int = 500,
        actor: str = "detector",
    ):
        if not specs:
            raise ValueError("Detector needs at least one ChannelSpec.")
        self.specs = list(specs)
        self.baselines_fn = baselines_fn
        self.rules = list(rules)
        self.expert_coeff = expert_coeff
        self.energy_coeff = energy_coeff
        self.trend_coeff = trend_coeff
        self.confidence = confidence
        self.actor = actor

        required = [s.name for s in self.specs if s.required]
        optional = [s.name for s in self.specs if not s.required]
        if not required:
            raise ValueError("Detector needs at least one required ChannelSpec.")
        self.suppressor = ArtifactSuppressor(self.specs)
        self.temporal = TemporalEngine(
            required, window_seconds=window_seconds, max_buffer=max_buffer, optional_names=optional,
        )
        self.kalman = KalmanSmoother(len(self.specs))
        self.calibrator = Calibrator() if enable_calibration else None
        self.drift = DriftDetector() if enable_drift else None
        self.escalation = escalation
        self.audit = AuditLedger()

        weights: Dict[str, float] = {}
        for s in self.specs:
            weights[f"{s.name}_dev"] = s.deviation_weight
            weights[f"{s.name}_mom"] = s.momentum_weight
        self.energy = DeviationEnergy(weights=weights)

    def _deviation_vector(self, sample: Sample, feats: Dict[str, float], context: Any) -> Dict[str, float]:
        base = self.baselines_fn(context)
        vec: Dict[str, float] = {}
        for s in self.specs:
            v = sample.channels.get(s.name)
            b = base.get(s.name)
            if v is not None and b:
                rel = s.adverse_direction * (v - b) / b
                vec[f"{s.name}_dev"] = max(0.0, rel)
            else:
                vec[f"{s.name}_dev"] = 0.0
            mom = feats.get(f"{s.name}_momentum", 0.0)
            vec[f"{s.name}_mom"] = max(0.0, s.adverse_direction * mom / s.momentum_scale)
        return vec

    def _risk(self, sample: Sample, feats: Dict[str, float], context: Any) -> RiskSignal:
        obs = np.array([feats.get(f"{s.name}_momentum", 0.0) for s in self.specs], dtype=float)
        smoothed = self.kalman.step(obs)
        trend_drive = float(sum(
            max(0.0, s.adverse_direction * smoothed[i] / s.momentum_scale)
            for i, s in enumerate(self.specs)
        ))

        expert_risk = float(sum(m.evaluate(sample, context) for m in self.rules))

        dev = self._deviation_vector(sample, feats, context)
        zero = {k: 0.0 for k in dev}
        energy = self.energy.energy(zero, dev)
        energy_term = 1.0 - math.exp(-energy)

        evidence = (
            self.expert_coeff * expert_risk
            + self.energy_coeff * energy_term
            + self.trend_coeff * trend_drive
        )
        fused = 1.0 - math.exp(-evidence)
        return RiskSignal(
            score=float(max(0.0, min(1.0, fused))),
            confidence=self.confidence,
            contributing={"expert": expert_risk, "energy_term": energy_term, "trend_drive": trend_drive},
            energy=energy,
            timestamp=sample.timestamp,
        )

    def process(self, key: str, sample: Sample, context: Any) -> Dict[str, Any]:
        clean = self.suppressor.suppress(key, sample)
        self.temporal.ingest(key, clean)
        feats = self.temporal.extract(key)

        if feats.status != "OK":
            return {"status": "warming_up", "key": key, "artifact_suppressed": clean.artifact_suppressed}

        sig = self._risk(clean, feats.features, context)
        score = sig.score
        if self.calibrator is not None:
            score = self.calibrator.calibrate(score)
        if self.drift is not None:
            self.drift.observe(score)
            if self.drift.active():
                score = min(1.0, score + 0.1)

        # Debounced alarm state (hysteresis + dwell). Note: this NEVER changes the
        # risk number — it only derives a stable alarm from it. Raw `risk` stays
        # the calibrated value so downstream scoring/validation is unaffected.
        alarm_info = self.escalation.update(key, score) if self.escalation is not None else None

        payload: Dict[str, Any] = {
            "key": key,
            "score": round(score, 4),
            "energy": round(sig.energy, 4),
            "artifact": clean.artifact_suppressed,
        }
        if alarm_info is not None:
            payload["alarm"] = alarm_info["alarm"]
        self.audit.append(actor=self.actor, action="evaluate_risk", payload=payload)

        result: Dict[str, Any] = {
            "status": "ok",
            "key": key,
            "risk": round(score, 4),
            "energy": round(sig.energy, 4),
            "contributing": {k: round(v, 4) for k, v in sig.contributing.items()},
            "artifact_suppressed": clean.artifact_suppressed,
        }
        if alarm_info is not None:
            result["alarm"] = alarm_info["alarm"]
            result["alarm_changed"] = alarm_info["changed"]
        return result
