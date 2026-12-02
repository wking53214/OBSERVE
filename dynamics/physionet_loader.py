"""
physionet_loader.py — read PhysioNet/CinC 2019 sepsis .psv files.

Format (from the dataset page): pipe-delimited, one row per hour, header
  HR|O2Sat|Temp|SBP|MAP|DBP|Resp|EtCO2|...labs...|Age|Gender|Unit1|Unit2|HospAdmTime|ICULOS|SepsisLabel
NaN marks a missing measurement. We map the three channels the Detector uses:
  HR    -> heart_rate
  O2Sat -> spo2
  Resp  -> respiratory_rate
and read Age (constant per file) and SepsisLabel (per hour).
Two optional channels are also read (used only when a pipeline asks for them):
  SBP   -> sbp          (systolic blood pressure, mmHg)
  Temp  -> temperature  (degrees Celsius)
Channels a pipeline does not use are ignored by the Detector.

Each subject becomes an hourly sequence of Samples plus the per-hour sepsis
labels. Timestamps are synthesized at one hour apart starting from an arbitrary
epoch — only the spacing matters to the trend window.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from dynamics_core import Sample

_EPOCH = datetime(2025, 1, 1, tzinfo=timezone.utc)

# channels we feed the Detector -> their PhysioNet column names
_CHANNEL_COLUMNS = {
    "heart_rate": "HR",
    "spo2": "O2Sat",
    "respiratory_rate": "Resp",
    "sbp": "SBP",
    "temperature": "Temp",
}


@dataclass
class LoadedSubject:
    subject_id: str
    age_years: float
    samples: List[Sample]            # one per hour
    sepsis_labels: List[int]         # SepsisLabel per hour (0/1), aligned to samples
    is_septic: bool                  # any SepsisLabel == 1
    label_onset_hour: Optional[int]  # index of first SepsisLabel == 1, else None


def _to_float(tok: str) -> Optional[float]:
    tok = tok.strip()
    if tok == "" or tok.lower() == "nan":
        return None
    try:
        v = float(tok)
        return None if math.isnan(v) else v
    except ValueError:
        return None


def load_psv(path: str) -> LoadedSubject:
    with open(path, "r") as f:
        lines = [ln.rstrip("\n") for ln in f if ln.strip() != ""]

    header = lines[0].split("|")
    idx = {name: i for i, name in enumerate(header)}
    for col in list(_CHANNEL_COLUMNS.values()) + ["Age", "SepsisLabel"]:
        if col not in idx:
            raise ValueError(f"{path}: expected column '{col}' not found in header")

    samples: List[Sample] = []
    labels: List[int] = []
    age: Optional[float] = None
    skipped = 0

    for row in lines[1:]:
        cells = row.split("|")
        if len(cells) != len(header):
            # A damaged or hand-edited row: skip it rather than crash the run.
            skipped += 1
            continue
        h = len(samples)
        channels: Dict[str, Optional[float]] = {}
        for chan, col in _CHANNEL_COLUMNS.items():
            channels[chan] = _to_float(cells[idx[col]])

        if age is None:
            age = _to_float(cells[idx["Age"]])

        lbl = _to_float(cells[idx["SepsisLabel"]])
        labels.append(int(lbl) if lbl is not None else 0)

        samples.append(Sample(timestamp=_EPOCH + timedelta(hours=h), channels=channels))

    if skipped:
        print(f"note: {path}: skipped {skipped} malformed row(s)")
    is_septic = any(v == 1 for v in labels)
    onset = next((i for i, v in enumerate(labels) if v == 1), None)
    subject_id = os.path.splitext(os.path.basename(path))[0]
    return LoadedSubject(
        subject_id=subject_id,
        age_years=age if age is not None else 60.0,
        samples=samples,
        sepsis_labels=labels,
        is_septic=is_septic,
        label_onset_hour=onset,
    )


def iter_psv_dir(directory: str):
    """Yield LoadedSubject for every .psv under a directory (recursively)."""
    for root, _dirs, files in os.walk(directory):
        for name in sorted(files):
            if name.endswith(".psv"):
                yield load_psv(os.path.join(root, name))


# ----------------------------------------------------------------------
# Synthetic .psv writer — used ONLY to exercise the loader/eval without the
# real download. Writes the exact column layout the real files use.
# ----------------------------------------------------------------------

_FULL_HEADER = (
    "HR|O2Sat|Temp|SBP|MAP|DBP|Resp|EtCO2|BaseExcess|HCO3|FiO2|pH|PaCO2|SaO2|AST|"
    "BUN|Alkalinephos|Calcium|Chloride|Creatinine|Bilirubin_direct|Glucose|Lactate|"
    "Magnesium|Phosphate|Potassium|Bilirubin_total|TroponinI|Hct|Hgb|PTT|WBC|"
    "Fibrinogen|Platelets|Age|Gender|Unit1|Unit2|HospAdmTime|ICULOS|SepsisLabel"
).split("|")


def write_synthetic_psv(path: str, rows: List[Dict[str, object]], age: float, gender: int = 1) -> None:
    """rows: list of per-hour dicts with optional HR/O2Sat/Resp/SBP/Temp/SepsisLabel.
    Everything else is written as NaN, matching real files."""
    idx = {name: i for i, name in enumerate(_FULL_HEADER)}
    out_lines = ["|".join(_FULL_HEADER)]
    for h, r in enumerate(rows):
        cells = ["NaN"] * len(_FULL_HEADER)
        for col in ("HR", "O2Sat", "Resp", "SBP", "Temp"):
            if r.get(col) is not None:
                cells[idx[col]] = f"{r[col]:.1f}"
        cells[idx["Age"]] = f"{age:.0f}"
        cells[idx["Gender"]] = str(gender)
        cells[idx["ICULOS"]] = str(h + 1)
        cells[idx["HospAdmTime"]] = "-10.00"
        cells[idx["SepsisLabel"]] = str(int(r.get("SepsisLabel", 0)))
        out_lines.append("|".join(cells))
    with open(path, "w") as f:
        f.write("\n".join(out_lines) + "\n")
