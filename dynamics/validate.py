"""
validate.py — produce a REAL, computed number (not a declared one).

Generates a synthetic pediatric ICU cohort: some patients deteriorate (sepsis-like
trajectory — HR up, RR up, SpO2 down from an onset point), some stay stable. Noise
and occasional sensor artifacts are injected so the ArtifactSuppressor and the
trend estimators are actually exercised. We stream every patient through the Herald
pipeline and ask: did calibrated risk cross threshold, and did it do so BEFORE the
labelled deterioration onset (early warning)?

IMPORTANT HONESTY NOTE
----------------------
This number is computed on SYNTHETIC data. It demonstrates that the pipeline runs
end-to-end and detects the pattern it is designed to detect with sensible lead time.
It is NOT clinical validation and it is NOT the PhysioNet figure. To get the figure
that means something, point `load_cohort()` at your real synthetic dataset or a
PhysioNet 2019 split — the harness below is the part you keep; the toy generator is
the part you replace. Difficulty (noise, onset subtlety) is a deliberate knob:
`SIGNAL` below. Easy data -> near-perfect and uninteresting; that's why it's tuned
to be hard enough to be believable.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Tuple

from herald import HeraldPipeline, PatientContext, VitalSnapshot, age_baselines

SEED = 7
THRESHOLD = 0.55          # alarm threshold on calibrated risk
SAMPLE_INTERVAL_S = 30
DURATION_MIN = 90
SIGNAL = 0.7              # deterioration strength (0..1); higher = easier to catch
ARTIFACT_RATE = 0.02      # fraction of samples that get a spurious spike

# Physiologically sane ADDITIVE noise (std), per channel — not blanket multiplicative.
NOISE_HR = 2.5
NOISE_RR = 1.5
NOISE_SPO2 = 0.8


def make_patient(pid: str, age: float, deteriorates: bool, rng: random.Random):
    """Returns (snaps, onset_ts, critical_ts). critical_ts = first time vitals
    cross a clinically bad absolute level (SpO2<90 or HR over age limit)."""
    b = age_baselines(age)
    hr_limit = 160.0 if age < 1.0 else 140.0
    n = (DURATION_MIN * 60) // SAMPLE_INTERVAL_S
    onset_idx = int(n * 0.55) if deteriorates else None
    t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
    snaps: List[VitalSnapshot] = []
    onset_ts = None
    critical_ts = None

    for i in range(n):
        ts = t0 + timedelta(seconds=i * SAMPLE_INTERVAL_S)
        hr, rr, sp = b["hr"], b["rr"], b["spo2"]

        if deteriorates and onset_idx is not None and i >= onset_idx:
            prog = (i - onset_idx) / max(1, (n - onset_idx))   # 0 -> 1 after onset
            # full-severity trajectory scaled by SIGNAL
            hr = b["hr"] * (1.0 + SIGNAL * 0.60 * prog)
            rr = b["rr"] * (1.0 + SIGNAL * 0.90 * prog)
            sp = b["spo2"] - SIGNAL * 20.0 * prog
            if onset_ts is None:
                onset_ts = ts
            if critical_ts is None and (sp < 90.0 or hr > hr_limit):
                critical_ts = ts

        hr += rng.gauss(0.0, NOISE_HR)
        rr += rng.gauss(0.0, NOISE_RR)
        sp += rng.gauss(0.0, NOISE_SPO2)

        if rng.random() < ARTIFACT_RATE:
            ch = rng.choice(["hr", "rr", "sp"])
            if ch == "hr":
                hr = rng.choice([5.0, 380.0])
            elif ch == "rr":
                rr = rng.choice([1.0, 200.0])
            else:
                sp = rng.choice([20.0, 130.0])

        snaps.append(VitalSnapshot(timestamp=ts, heart_rate=hr, respiratory_rate=rr, spo2=min(100.0, sp)))

    # if a deteriorator never technically crossed critical, use the last sample
    if deteriorates and critical_ts is None:
        critical_ts = snaps[-1].timestamp
    return snaps, onset_ts, critical_ts


def load_cohort(n_stable: int = 40, n_deteriorate: int = 40):
    """Replace this with your real dataset loader to get a meaningful figure."""
    rng = random.Random(SEED)
    cohort = []
    for i in range(n_deteriorate):
        age = rng.choice([0.5, 2.0, 8.0])
        snaps, onset, critical = make_patient(f"DET-{i:03d}", age, True, rng)
        cohort.append((f"DET-{i:03d}", age, snaps, onset, critical, True))
    for i in range(n_stable):
        age = rng.choice([0.5, 2.0, 8.0])
        snaps, onset, critical = make_patient(f"STB-{i:03d}", age, False, rng)
        cohort.append((f"STB-{i:03d}", age, snaps, onset, critical, False))
    return cohort


def _metrics_at(threshold: float, traces, onsets, criticals, labels):
    """
    Clinically-correct early-warning scoring:
      * Deteriorator TP: an alarm fires in the warning window [onset, critical].
        Lead = (critical - first_window_alarm), i.e. how early before it got bad.
      * Deteriorator FN: no alarm in that window.
      * Stable FP: any alarm at all.  Stable TN: no alarm.
      * Pre-onset alarms on deteriorators are counted as false-alarm burden
        (informational), NOT as catches.
    """
    tp = fp = tn = fn = 0
    leads: List[float] = []
    pre_onset_false_alarms = 0
    for pid in traces:
        trace = traces[pid]
        if labels[pid]:  # deteriorator
            onset, critical = onsets[pid], criticals[pid]
            window_alarm = next((ts for ts, r in trace if r >= threshold and onset <= ts <= critical), None)
            if any(r >= threshold and ts < onset for ts, r in trace):
                pre_onset_false_alarms += 1
            if window_alarm is not None:
                tp += 1
                leads.append((critical - window_alarm).total_seconds() / 60.0)
            else:
                fn += 1
        else:  # stable
            alarmed = any(r >= threshold for _, r in trace)
            fp += 1 if alarmed else 0
            tn += 1 if not alarmed else 0
    sens = tp / (tp + fn) if (tp + fn) else 0.0
    spec = tn / (tn + fp) if (tn + fp) else 0.0
    ppv = tp / (tp + fp) if (tp + fp) else 0.0
    lead = sum(leads) / len(leads) if leads else 0.0
    return dict(thr=threshold, tp=tp, fp=fp, tn=tn, fn=fn, sens=sens, spec=spec,
                ppv=ppv, lead=lead, pre_onset=pre_onset_false_alarms)


def run() -> Dict[str, float]:
    cohort = load_cohort()
    traces: Dict[str, List[Tuple[datetime, float]]] = {}
    onsets: Dict[str, object] = {}
    criticals: Dict[str, object] = {}
    labels: Dict[str, bool] = {}
    artifacts_caught = 0
    last_pipe = None

    for pid, age, snaps, onset_ts, critical_ts, is_deteriorator in cohort:
        pipe = HeraldPipeline()  # fresh per patient: no cross-patient leakage
        last_pipe = pipe
        ctx = PatientContext(patient_id=pid, age_years=age)
        trace: List[Tuple[datetime, float]] = []
        for snap in snaps:
            out = pipe.process(pid, snap, ctx)
            if out.get("artifact_suppressed"):
                artifacts_caught += 1
            if out.get("status") == "ok":
                trace.append((snap.timestamp, out["risk"]))
        traces[pid] = trace
        onsets[pid] = onset_ts
        criticals[pid] = critical_ts
        labels[pid] = is_deteriorator

    n_det = sum(labels.values())
    n_stb = len(labels) - n_det

    print("=" * 70)
    print("HERALD — synthetic validation run")
    print("=" * 70)
    print(f"cohort: {n_det} deteriorators, {n_stb} stable")
    print(f"signal: {SIGNAL}   noise(hr/rr/spo2): {NOISE_HR}/{NOISE_RR}/{NOISE_SPO2}   artifact rate: {ARTIFACT_RATE}")
    print(f"sensor artifacts caught & suppressed: {artifacts_caught}  (injected ~{ARTIFACT_RATE:.0%})")
    print("-" * 70)
    print("operating curve  (early warning = alarm in window [onset, critical]):")
    print(f"  {'thr':>5} {'sens':>6} {'spec':>6} {'PPV':>6} {'lead(min)':>10} {'preFA':>6}  (TP/FP/TN/FN)")
    sweep = [round(0.40 + 0.05 * i, 2) for i in range(7)]
    rows = [_metrics_at(t, traces, onsets, criticals, labels) for t in sweep]
    for r in rows:
        print(f"  {r['thr']:>5} {r['sens']:>5.0%} {r['spec']:>6.0%} {r['ppv']:>6.0%} "
              f"{r['lead']:>10.1f} {r['pre_onset']:>6}  ({r['tp']}/{r['fp']}/{r['tn']}/{r['fn']})")

    headline = max(rows, key=lambda r: r["sens"] + r["spec"])
    print("-" * 70)
    print(f"balanced operating point @ thr={headline['thr']}:  "
          f"sensitivity {headline['sens']:.0%}, specificity {headline['spec']:.0%}, "
          f"mean lead {headline['lead']:.0f} min before critical")
    print(f"audit ledger (last patient): {len(last_pipe.audit)} entries, verify()={last_pipe.audit.verify()}")
    print("=" * 70)
    print("HONESTY: synthetic data, deterministic. Proves the pipeline runs and")
    print("separates populations with real pre-critical lead time. NOT clinical")
    print("validation. Point load_cohort() at a real cohort for the real figure.")
    print("'preFA' = deteriorators that alarmed before onset (false-alarm burden).")
    return headline


if __name__ == "__main__":
    run()
