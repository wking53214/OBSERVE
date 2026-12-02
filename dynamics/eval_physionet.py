"""
eval_physionet.py — run the adult-ICU pipeline over a PhysioNet 2019 cohort and
compute an early-warning operating curve.

Usage:
  python3 eval_physionet.py /path/to/physionet2019/training [limit] [sets]   # real data
  python3 eval_physionet.py                                                  # synthetic self-test

  sets: comma-separated signal sets to compare (default base,sbp,sbp_temp).
        base     = HR, RR, SpO2 (the original detector)
        sbp      = base + systolic blood pressure
        sbp_temp = base + SBP + temperature
  Each set adds one signal to the one before it, so the change each signal
  causes can be read off row by row.

Metric (early warning, per the dataset's 6-hour-shifted label):
  * Septic subject  -> TP if the detector's risk crosses threshold at or before
    the first SepsisLabel==1 hour (i.e. predicts before the already-6h-early label
    even turns on). Lead is reported to actual sepsis onset t_sepsis = onset + 6.
  * Septic subject  -> FN if it never crosses at/before that hour.
  * Non-septic      -> FP if risk ever crosses; TN otherwise.
This mirrors validate.py's structure; it is a transparent operating curve, not the
Challenge's utility score (that is a different, weightier metric).

Lead time (corrected Nov 2026). The first version measured lead from the FIRST
time risk ever crossed the threshold. With low specificity that crossing is often
hours or days before any real warning sign, so it inflated lead (about 57 h on
500 real subjects). Lead is now measured from the start of the LAST alarm run
that began at or before the label hour: the warning a clinician would actually
be looking at. Reported as the median, plus the share of caught patients whose
alarm was still on at the label hour.

False-alarm hours. Specificity here is per patient ("did a non-septic patient
ever alarm?"), which punishes long stays. 'FA hrs' adds a per-hour view: the
share of scored non-septic hours spent above threshold.
"""

from __future__ import annotations

import os
import sys
import random
import tempfile
from typing import Dict, List, Optional, Tuple

from adult_config import AdultICUPipeline, AdultContext, SIGNAL_SETS
from physionet_loader import iter_psv_dir, write_synthetic_psv, LoadedSubject


def _stream_subject(subj: LoadedSubject, extra_signals: tuple = ()) -> List[Tuple[int, float]]:
    """Return [(hour_index, risk)] for hours where the detector produced a score."""
    pipe = AdultICUPipeline(extra_signals=extra_signals)   # fresh per subject: no leakage
    ctx = AdultContext(subject_id=subj.subject_id, age_years=subj.age_years)
    trace: List[Tuple[int, float]] = []
    for h, sample in enumerate(subj.samples):
        out = pipe.process(subj.subject_id, sample, ctx)
        if out.get("status") == "ok":
            trace.append((h, out["risk"]))
    return trace


def warning_lead(trace: List[Tuple[int, float]], thr: float, onset: int) -> Optional[Tuple[float, bool]]:
    """Lead for one septic subject, or None if it never alarmed by the label hour.

    Returns (lead_hours, still_on_at_label). Lead runs from the start of the
    last alarm run that began at or before the label hour to actual sepsis
    onset (label hour + 6). A run is a stretch of consecutive scored hours at or
    above threshold."""
    run_start: Optional[int] = None
    last_start: Optional[int] = None
    on_at_label = False
    for h, r in trace:
        if h > onset:
            break
        if r >= thr:
            if run_start is None:
                run_start = h
            last_start = run_start
            on_at_label = True
        else:
            run_start = None
            on_at_label = False
    if last_start is None:
        return None
    return float(onset + 6 - last_start), on_at_label


def _median(xs: List[float]) -> float:
    if not xs:
        return 0.0
    ys = sorted(xs)
    m = len(ys) // 2
    return ys[m] if len(ys) % 2 else (ys[m - 1] + ys[m]) / 2.0


def _metrics_at(thr: float, traces, septic, onsets) -> Dict[str, float]:
    tp = fp = tn = fn = 0
    leads: List[float] = []
    still_on = 0
    fa_hours = scored_neg_hours = 0
    for sid, trace in traces.items():
        if septic[sid]:
            got = warning_lead(trace, thr, onsets[sid])
            if got is not None:
                tp += 1
                leads.append(got[0])
                still_on += 1 if got[1] else 0
            else:
                fn += 1
        else:
            above = sum(1 for _, r in trace if r >= thr)
            fa_hours += above
            scored_neg_hours += len(trace)
            fp += 1 if above else 0
            tn += 1 if not above else 0
    sens = tp / (tp + fn) if (tp + fn) else 0.0
    spec = tn / (tn + fp) if (tn + fp) else 0.0
    ppv = tp / (tp + fp) if (tp + fp) else 0.0
    return dict(
        thr=thr, tp=tp, fp=fp, tn=tn, fn=fn, sens=sens, spec=spec, ppv=ppv,
        lead=_median(leads),
        on_at_label=(still_on / tp) if tp else 0.0,
        fa_hours=(fa_hours / scored_neg_hours) if scored_neg_hours else 0.0,
    )


DEFAULT_SETS = ("base", "sbp", "sbp_temp")


def evaluate(subjects: List[LoadedSubject], signal_set: str = "base") -> Dict[str, object]:
    extra = SIGNAL_SETS[signal_set]
    traces: Dict[str, List[Tuple[int, float]]] = {}
    septic: Dict[str, bool] = {}
    onsets: Dict[str, int] = {}
    n_sep = n_stb = 0
    for subj in subjects:
        traces[subj.subject_id] = _stream_subject(subj, extra)
        septic[subj.subject_id] = subj.is_septic
        onsets[subj.subject_id] = subj.label_onset_hour if subj.label_onset_hour is not None else 0
        n_sep += 1 if subj.is_septic else 0
        n_stb += 0 if subj.is_septic else 1

    sweep = [round(0.40 + 0.05 * i, 2) for i in range(7)]
    rows = [_metrics_at(t, traces, septic, onsets) for t in sweep]

    print("=" * 72)
    print(f"ADULT ICU (PhysioNet/CinC 2019 format) — early-warning operating curve  [signals: {signal_set}]")
    print("=" * 72)
    print(f"cohort: {n_sep} septic, {n_stb} non-septic")
    print(f"  {'thr':>5} {'sens':>6} {'spec':>6} {'PPV':>6} {'FA hrs':>7} {'lead(h)':>8} {'on@lbl':>7}  (TP/FP/TN/FN)")
    for r in rows:
        print(f"  {r['thr']:>5} {r['sens']:>5.0%} {r['spec']:>6.0%} {r['ppv']:>6.0%} {r['fa_hours']:>7.0%} "
              f"{r['lead']:>8.1f} {r['on_at_label']:>7.0%}  ({r['tp']}/{r['fp']}/{r['tn']}/{r['fn']})")
    headline = max(rows, key=lambda r: r["sens"] + r["spec"])
    print("-" * 72)
    print(f"balanced operating point @ thr={headline['thr']}:  "
          f"sensitivity {headline['sens']:.0%}, specificity {headline['spec']:.0%}, "
          f"median lead {headline['lead']:.1f} h before sepsis onset")
    print("=" * 72)
    headline = dict(headline, signal_set=signal_set, rows=rows)
    return headline


def compare(subjects: List[LoadedSubject], sets=DEFAULT_SETS) -> List[Dict[str, object]]:
    """Run each signal set over the same subjects and print one comparison table
    at the same threshold for every set, so a change in a row comes only from the
    signal that set adds."""
    results = [evaluate(subjects, name) for name in sets]
    thresholds = [r["thr"] for r in results[0]["rows"]]
    print()
    print("SIDE BY SIDE (same subjects, same threshold; each row adds one signal)")
    for thr in (0.55, 0.7):
        if thr not in thresholds:
            continue
        print(f"  @ thr={thr}")
        print(f"    {'signals':<10} {'sens':>6} {'spec':>6} {'PPV':>6} {'FA hrs':>7} {'lead(h)':>8}")
        for res in results:
            r = next(x for x in res["rows"] if x["thr"] == thr)
            print(f"    {res['signal_set']:<10} {r['sens']:>5.0%} {r['spec']:>6.0%} {r['ppv']:>6.0%} "
                  f"{r['fa_hours']:>7.0%} {r['lead']:>8.1f}")
    return results


# ----------------------------------------------------------------------
# Synthetic cohort (self-test) — writes real-format .psv files, then loads them
# back through the exact same path the real data would take.
# ----------------------------------------------------------------------

def _make_rows(deteriorate: bool, rng: random.Random) -> Tuple[List[dict], Optional[int]]:
    n = 40
    onset = None
    if deteriorate:
        ramp_start = 15           # vitals start drifting
        t_sepsis = 30             # actual sepsis onset
        onset = t_sepsis - 6      # SepsisLabel turns 1 here (24)
    rows = []
    for h in range(n):
        hr, rr, sp, sbp, temp = 75.0, 16.0, 97.0, 120.0, 37.0
        if deteriorate and h >= ramp_start:
            p = (h - ramp_start) / (n - ramp_start)
            hr += 55.0 * p
            rr += 16.0 * p
            sp -= 14.0 * p
            sbp -= 30.0 * p
            temp += 1.8 * p
        hr += rng.gauss(0, 2.0)
        rr += rng.gauss(0, 1.0)
        sp += rng.gauss(0, 0.6)
        sbp += rng.gauss(0, 4.0)
        temp += rng.gauss(0, 0.15)
        row = {
            "HR": round(hr, 1),
            "O2Sat": round(min(100.0, sp), 1) if rng.random() > 0.12 else None,  # occasional dropout
            "Resp": round(rr, 1) if rng.random() > 0.12 else None,
            "SBP": round(sbp, 1) if rng.random() > 0.15 else None,
            "Temp": round(temp, 1) if rng.random() > 0.60 else None,   # temp is charted sparsely
            "SepsisLabel": 1 if (deteriorate and h >= onset) else 0,
        }
        rows.append(row)
    return rows, onset


def build_synthetic_cohort(directory: str, n_sep: int = 25, n_stb: int = 25, seed: int = 3) -> None:
    rng = random.Random(seed)
    for i in range(n_sep):
        rows, _ = _make_rows(True, rng)
        write_synthetic_psv(os.path.join(directory, f"p{i:05d}.psv"), rows, age=float(rng.randint(40, 85)))
    for i in range(n_stb):
        rows, _ = _make_rows(False, rng)
        write_synthetic_psv(os.path.join(directory, f"q{i:05d}.psv"), rows, age=float(rng.randint(40, 85)))


def run(directory: Optional[str] = None, limit: Optional[int] = None, sets=DEFAULT_SETS):
    if directory:
        subjects = []
        for subj in iter_psv_dir(directory):
            subjects.append(subj)
            if limit and len(subjects) >= limit:
                break
        print(f"loaded {len(subjects)} real subjects from {directory}")
    else:
        tmp = tempfile.mkdtemp(prefix="synth_psv_")
        build_synthetic_cohort(tmp)
        subjects = list(iter_psv_dir(tmp))
        print(f"[self-test] built + loaded {len(subjects)} synthetic subjects in real .psv format")
    return compare(subjects, sets)


if __name__ == "__main__":
    directory = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None
    limit = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else None
    sets = tuple(sys.argv[3].split(",")) if len(sys.argv) > 3 else DEFAULT_SETS
    bad = [x for x in sets if x not in SIGNAL_SETS]
    if bad:
        sys.exit(f"unknown signal set(s): {bad}; choose from {sorted(SIGNAL_SETS)}")
    run(directory, limit, sets)
