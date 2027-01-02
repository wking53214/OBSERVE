# OBSERVE

Observation and state-assessment code for ≡TACK, with pediatric physiological monitoring as the worked example. **Not for clinical use.** It has not been clinically validated or reviewed by a clinician, and it is not a medical device.

**Interim metrics (owner statement, 2026-11-30).** The owner states that, until a pediatric clinician reviews the scoring, the thresholds and metrics in use are a common-sense proxy drawn from a public internet search for appropriate pediatric vital-sign measures. This repository does not cite those sources, and a clinician has not verified them. Professional clinical review is required and is not yet done. Nothing here is for clinical use.


Status: downstream copy. Test counts re-run 2026-12-09 at commit `00ae798`; the other text was last checked 2026-11-19 at commit `32d5620`, except the lines on the retired tree, observe-perceive PR #112, the clinical gaps, CI, the CNS gates and the documentation list, re-checked 2026-12-10 against `3e8f73a`. This repo's history was rewritten after the 2026-11-15 review; every root file is unchanged by that rewrite. License: Apache-2.0 (`LICENSE`).

## Role Within ≡TACK

- **What it is.** The observation stage: it turns vitals into a regime, risk score and an escalation flag. It is a downstream copy of the engine in `observe-perceive`, plus OBSERVE-only wiring (`observe_engine_gate.py`, `observe_clinical_risk_adapter.py`, `cns_connector.py`).
- **What it owns.** The choice of when the behavioral engine runs (`observe_engine_gate.py`, currently the `conservative_legacy` rule), and its own clinical adapter wiring. It does not own the engine: `observe_consolidated.py` is a byte-for-byte copy of observe-perceive `fb8673e`.
- **What it contributes.** The observation concept and a reference for the extracted detectors in `interconnected_alpha` and `interconnected_zeta`.
- **What it does not own.** Authorization, execution, custody, admission, or the orchestrator (observe-perceive). It does not own policy, but PERCEIVE policy files sit in this tree.
- **Depends on.** observe-perceive (engine source). Optional CNS v5.0.0 for the connector (`requirements-cns.txt`). The nested `sentinel_os/` tree that came from sentinel_os and GSA-815 was retired on 2026-12-02.
- **Depended on by.** UNKNOWN. No consumer was found or inspected.
- **Verified versus declared.** Verified: root copy matches its pins (`VENDORED.md`, checked by `test_observe_invariants.py`). Declared only: the planned order below. The "paired with PERCEIVE" relationship is tested in observe-perceive, on its own copies of the engine and of PERCEIVE (`test_cns_composition.py`, observe-perceive PR #112, merged 2026-11-22 as `5088545`), not here. Nothing in this repo is on the orchestrator path (observe-perceive's `GovernanceOrchestrator`).
- **Governance and control design.** OBSERVE's output is evidence, not authority. A regime or escalation flag is a signal for a downstream stage. It is not a decision.

## Known upstream fixes (this copy was re-synced)

**Root engine (re-synced 2027-01-02 to observe-perceive `fb8673e`, see `VENDORED.md`; before that 2026-12-04 to `cdb4e41` and 2026-11-23 to `8d70b95`, which carries new provisional age-band limits, see `UPSTREAM.md`). Earlier note (2026-11-19):** The root engine was then observe-perceive `d596262`. Between `d596262` and observe-perceive's head `34894bb` the engine files were unchanged (INSPECTED with `git diff`, 2026-11-19), so the root engine was current at that date. The four escalation fixes that earlier versions of this section listed (cooldown hiding a severity increase, dwell on an already-escalated patient who worsens, escalation state for an unrecorded reading, a hard rule averaged away by history) were part of this re-sync. Re-checking each one against the new engine has not been done.

**This re-sync changes scoring and has NOT been clinically reviewed.** On the recorded 600-reading corpus it differs from the old engine on 79 fields; 50 readings change regime or escalation, 43 more cautious and 7 less cautious. See `docs/ENGINE_RESYNC_DIFFERENCES.md` and `docs/ENGINE_RESYNC_DISPOSITIONS.md`. Do not treat the new engine as clinically approved.

**Nested copy retired.** The `sentinel_os/` tree, which held an older engine snapshot, was retired on 2026-12-02 and is kept in Graveyard at `OBSERVE/2026-12-02-vendored-sentinel_os/`.

## Pipeline position

**OBSERVATION.** Evidence-bearing state assessment. Does not authorize.

What runs today is observe-perceive's `GovernanceOrchestrator` (INSPECTED in its `governance_orchestrator.py` at `b4f4c62`, 2026-11-19). It uses observe-perceive's own copy of the engine. It does not import this repo.

```text
(caller)  optional Governance_Gateway admission, passed in
   │
   ▼
OBSERVE assessment            observe-perceive's observe_consolidated (dwell and cooldown locks are inside it)
   ▼
admission and source-time checks
   ▼
PERCEIVE
   ▼
fortress-kernel containment   opt-in
   ▼
Conservation_Kernel
   ▼
execution approval and scope check
   ▼
executor (execution_guard), then the audit-chain link
```

### Planned order (design, not what runs)

```text
Admission → OBSERVE (this repo / observe_consolidated) → Locks → PERCEIVE → Decision → Conservation → Execution → Custody
```

This is the order the architecture text describes. It differs from what runs: OBSERVE runs before the admission check, the locks are part of OBSERVE, and the engine that runs is observe-perceive's, not this repo's.

Paired with PERCEIVE inside [`observe-perceive`](https://github.com/wking53214/observe-perceive). Named-Keys extraction: [`interconnected_alpha`](https://github.com/wking53214/interconnected_alpha). This repository is **not** on the orchestrator path; it is the observation concept. One piece moved the other way: this repo's `cns_connector.py` confirms an OMEGA verdict's evidence by re-running the recorded engines, because `active_engines` lists selected engines, abstaining ones included. That check was ported to observe-perceive as `confirmed_evidence` (PR #112, step 14), where the gates had read selection as evidence.

## 2. Full System Scope & Architectural Depth

Intended pipeline:

```text
SIGNAL → VALIDATE → OBSERVATION → ASSESSMENT → FUSION → REGIME → EVIDENCE
```

Missing evidence is not evidence of normality (abstention is first-class). Observation before governance. No silent normalization.

What actually lives in this checkout:

| Path | What it is |
|---|---|
| `observe_consolidated.py` | The OBSERVE engine: RiskAdapters, EscalationPolicy, fusion. **Copied byte-for-byte from observe-perceive `fb8673e`** (never edited here), with its seven sibling modules `cassette.py`, `pediatric_cassette.py`, `kalman_trajectory.py`, `governance_contracts.py`, `clinical_settings.py`, `log_redaction.py` and `logic_stamp.py`. |
| `observe_engine_gate.py` | OBSERVE's own: the one place that chooses when the behavioral engine runs (`conservative_legacy`, OBSERVE's rule, until a pediatrician signs off upstream's widened rule). |
| `clinician_review.py` | OBSERVE's own: records a human reviewer's regime for a verdict as a `CLINICIAN_REVIEW` entry in the engine's audit ledger, beside the system output, which it never changes (`reviewed_regime` gives the reviewer's regime when there is one). A seam, not a validation: nothing here is for clinical use. |
| `observe_clinical_risk_adapter.py` and `clinical_*` | Clinical wiring. Three files in this tree do not import (EXECUTED 2026-11-16): `clinical_capacity_orchestration_source.py` needs a `perceive_consolidated` module that is not here, and `clinical_governance_ledger_source.py` and `perceive_policy_enforcement_source.py` are reconstructed files that raise a SyntaxError. The capacity, ledger and policy adapters have had root tests since 2027-01-02 (`test_clinical_adapters.py`). The capacity adapter never defers a critical patient, or one whose vitals are missing, unreadable or impossible; such vitals count as at least a warning. A heart rate of 0 is at least a warning in the capacity and risk adapters and in the engine, and is never deferred; neither adapter has a rule for any other low heart rate. Its governance step approves every request, and its audit hashes are placeholder text. |
| `perceive_policy_enforcement_*` | PERCEIVE copies / flattened sources — **policy code in an observation repo**. |
| `docs/CLINICAL_SCORING.md` | Scoring notes. |
| `dynamics/` | A separate research detector (adult sepsis, PhysioNet 2019), with its own README and tests. Not wired into the root engine; it imports numpy. See `dynamics/README.md`. |

`RiskAdapters.heuristic` (age-adjusted single-vital thresholds) and `behavioral_vaccine` (fixed-threshold syndromes + score modulation) are the extraction source for α. `EscalationPolicy` (dwell, cooldown, one shared regime per patient) is the extraction source for ζ.

## 3. What It Does NOT Do / Non-Goals

- Does **not** authorize, execute, or conserve transformations.
- Does **not** substitute for Gateway admission.
- Does **not** ship as a medical device. No clinical validation study.
- Does **not** provide the orchestrator (observe-perceive does).
- Does **not** own custody (sentinel_os does). The stale copy of that kernel that used to be nested in this repo was retired on 2026-12-02.

## 4. Brutally Honest Current Status & Gaps

| Gap | Detail |
|---|---|
| Engine copies | The root engine is a byte-identical copy of observe-perceive `fb8673e` (pinned in `VENDORED.md`, checked by `test_observe_invariants.py`). |
| Clinical gaps | Commercial red team: missed/late pediatric detections and sensor-fault gaps recorded as expected failures (xfail, `clinical_gaps.py`) in observe-perceive. This repo does not close them. |
| Uncalibrated constants | `PEDIATRIC_NORMS`, dwell, lock_seconds, syndrome weights (`0.40`/`0.35`) — copied into α without independent validation. |
| Age-adjustment asymmetry | Syndromes not age-adjusted. Preserved, not a bug, but unsafe to treat as a finished clinical model. |
| PERCEIVE files in-tree | Observation/policy seam is blurred in the file tree even if the architecture text separates them. |
| Not commercially relevant as a sepsis product | Explicit audit finding. Use as the hard-domain reference for the spine. |

No `pyproject.toml` at repo root. Not an installable observation package.

## 5. Core Invariants & Guarantees

- Observation ≠ policy ≠ authorization (claimed; tree mixing undermines the claim).
- Abstention is representable.
- Named conditions in RiskAdapters are deterministic given finite vitals.

No guarantee of sensitivity/specificity, calibration, or that this tree is the engine the orchestrator runs.

The only real-data result in this repository is for the separate adult detector in `dynamics/`, not this engine: 73% sensitivity and 10% specificity on 500 PhysioNet 2019 subjects, with its provenance and caveats in [`dynamics/README.md`](dynamics/README.md). No real-data result for this engine is recorded here.

## 6. Inputs, Outputs & Type Contracts

Live types live in `observe_consolidated.py` (also in observe-perceive): `VitalsSnapshot`-like records, fused verdict (`risk_score`, `regime`, `confidence`, `entropy`, `active_engines`, `triggered_rules`, `timestamp`, `audit_hash`, `escalation_required`, `decision_fingerprint`). α's `VitalsObservation` is a strict subset.

## 7. Stack Integration Topology

```text
observe-perceive:observe_consolidated.py  (LIVE)  ──copied──►  this repo:observe_consolidated.py
        │                                         │
        ├── extracted detectors ──► interconnected_alpha
        └── EscalationPolicy   ──► interconnected_zeta
```

See `VENDORED.md` and `UPSTREAM.md` for the intended relationship.

## Install and quick start

No installable package: there is no `pyproject.toml`. Run the root suite from a checkout:

```
pip install pytest
python -m pytest -q test_*.py
```

Optional pieces (EXECUTED 2026-12-09, Python 3.13): `pip install -r requirements-cns.txt` adds the CNS gate contract for `cns_connector.py`, and the `dynamics/` suite needs numpy and is run from its own folder (`pip install numpy pytest`, then `cd dynamics && python -m pytest -q`; 77 passed).

The nested `sentinel_os/` suite and its non-blocking CI step were retired on 2026-12-02. CI (`.github/workflows/tests.yml`, Python 3.12) has two jobs. Job `test`: a blocking root step that names nine test files, including `test_observe_gate_sync.py` and `test_domain_signal_validator.py` (added to it on 2026-12-02); a step that runs `dynamics/`; `ruff check .` (ruff 0.15.22; `ruff.toml` excludes the two reconstructed `*_source.py` records); and `bandit -r . -ll`. Job `cns`: installs `requirements-cns.txt` and runs `test_cns_connector.py` and `test_cns_pin.py` with `OBSERVE_REQUIRE_CNS=1`, so a missing CNS fails instead of skipping. INSPECTED; every step of both jobs passed on `3e8f73a` (Actions run 48410920722).

## Testing and verification

EXECUTED 2026-11-15 (Python 3.13), root suite `test_*.py`: 155 passed, 1 skipped. Same result on 2026-11-19 at `32d5620`, and 186 passed with `requirements-cns.txt` installed. Re-run 2026-12-09 at `00ae798`: 194 passed, 1 skipped without `requirements-cns.txt`, 225 passed with it, and the `dynamics/` suite 77 passed. That covers the root engine copy, the invariants and pin test, the clinical adapter, the engine gate and the CNS connector. It does not show the engine is clinically correct. Clinical gaps recorded upstream are not closed here.

## Failure behavior and trust

Missing evidence is meant to abstain, not read as normal. EXECUTED 2026-11-16 through `make_engine`: a missing or non-numeric vital sign gave WARNING with escalation and a `DATA_INTEGRITY_FAULT` finding. A missing or invalid age uses generic norms and the engine logs `age_months missing ... using generic norms`. EXECUTED 2026-12-09 at `00ae798`: an SpO2 of 70 with no age, a `None` age, a text age, a negative age and a NaN age each gave WARNING with escalation, the same as with an age of 24 months, and never STABLE. The 2026-11-16 finding that a missing or invalid age fails open (a critical oxygen reading rated STABLE) was not reproduced. Context trust-boundary handling (`sanitize_context`) is in this copy: `observe_consolidated.py` defines it and `evaluate` calls it (INSPECTED 2026-11-16). `UPSTREAM.md` still says this copy lacks it; that text describes the 2026-09-07 state.

Optional CNS gates (`cns_connector.py`, needs `requirements-cns.txt`). `ObserveCnsGate("alpha")` refuses vitals that fail sensor-plausibility checks before any scoring. `ObserveCnsGate("omega", engine=...)` refuses a verdict that is partial or that no engine backed with evidence, after checking that its audit-ledger entry still hashes to itself and that its decision fingerprint matches the record; built without an engine it never passes a verdict. A refusal a fresh reading can fix is RETRY; anything else is TERMINAL_BREACH. The gates never authorize anything (module docstring; tested by `test_cns_connector.py` in the CI `cns` job).

## Documentation

`UPSTREAM.md` and `VENDORED.md` (what is copied and from where), `RECONCILE_UPSTREAM_PLAN.md`, `RESILIENCE_INTEGRATION_ASSESSMENT.md`, `docs/CLINICAL_SCORING.md` (for clinical review; not yet reviewed), `docs/CLINICAL_REVIEW_SHEET_v1.md`, `docs/ENGINE_RESYNC_DIFFERENCES.md` and `docs/ENGINE_RESYNC_DISPOSITIONS.md` (the re-sync scoring changes), `dynamics/README.md`, `docs/CHANGELOG.md`. `docs/sentinel-os-status-v1.md` is a historical page about the sentinel_os repository as of July 2026, not about OBSERVE.

Maintainer: William N. King.
