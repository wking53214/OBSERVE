# Changelog

Dated, human-readable summary of notable changes. Git history has the
full detail; this is the skim version.

## 2027-01-02 (a heart rate of 0 always reaches a person)

- **Engine re-synced from observe-perceive `fb8673e` (PR #141)**: a heart
  rate of exactly 0 is at least a warning and pages on the first reading.
  It was reported stable before. `VENDORED.md` has the pins.
- **Capacity and clinical risk adapters**: the same rule. A busy site never
  defers it, and a critical patient stays critical.
- Heart rates above 0 are scored as before. A heart rate of 20 alone still
  pages nobody; `docs/CLINICAL_SCORING.md` Q4a.2 asks a clinician about it.

## 2027-01-02 (the six adapter gaps are closed)

- **Capacity adapter**: a busy site no longer defers a critical patient. A
  heart rate or oxygen reading that is missing, unreadable or physically
  impossible is no longer replaced by a normal value: it is listed in
  `validation_faults`, counts as at least a warning, escalates, and is
  never deferred. A readable warning is still deferred above 80% full.
- **Ledger and policy adapters**: stored events and audit entries are
  copied on the way in and out, so a caller cannot change them afterwards.

## 2027-01-02 (tests for the capacity, ledger and policy adapters)

- **`test_clinical_adapters.py` added** and run by CI. It covers the three
  adapters no root test reached. No adapter changed. Six tests are strict
  expected failures, one for each known gap the work turned up: three in
  the capacity adapter, two in the ledger, one in the policy adapter. The
  README's clinical row says what they are.

## 2027-01-02 (the adapters' registration check is named for what it does)

- **`validate_handshakes` is now `check_modules_registered`** in the four
  adapters (clinical risk, capacity, ledger, policy). It was described as
  authentication, but each class is marked by its own decorator, so it can
  only catch a class nobody registered. What it accepts and refuses is the
  same; the name, the docstring and the error text changed, and the
  `_gaps_authenticated` mark is gone (`_registered` was always set with it).

## 2026-12-04 (engine re-synced from observe-perceive cdb4e41)

- **`observe_consolidated.py` re-synced** (findings DR-G3-005 and
  S36-100). Upstream renamed `RiskAdapters.bayesian` to
  `RiskAdapters.zscore_deviation` and `BayesianFusion` to
  `ConfidenceWeightedFusion`, keeping the old names as aliases and the
  engine id `bayesian`, and maps an unreadable epistemic status to UNKNOWN.
  Pins updated in `VENDORED.md` and `test_observe_invariants.py`;
  `docs/CLINICAL_SCORING.md` sections 4b and 5a name the new classes.

## 2026-12-04 (PhysioNet result provenance)

- **`dynamics/README.md` corrected** (finding DR-G7-006). The owner's
  PhysioNet 2019 run is dated 2026-06-23, not November; the counts
  (33/410/45/12 at threshold 0.7), the command, the missing results file
  and the code-version caveat are now stated. The root `README.md` says
  the result belongs to the `dynamics/` detector, not the root engine.
  Not rerun; reproducing it needs the Challenge data.

## 2026-12-04 (reviewer decisions recorded beside the output)

- **`clinician_review.py` added** (finding DR-G3-006). `record_review`
  records a named reviewer's regime and reason for a verdict as a
  `CLINICIAN_REVIEW` entry in the engine's own audit ledger, next to the
  system's recorded regime and risk; `reviewed_regime` returns the latest
  reviewer regime, or the verdict's own regime when there is no review. The
  engine and its outputs are unchanged, with or without a review. Tested in
  `test_clinician_review.py`. This is a seam, not a clinical validation.

## 2026-12-02 (root code linted)

- **ruff and bandit check OBSERVE's own code in CI** (ruff pinned at
  0.15.22, bandit at medium severity and above). This closes the known gap
  recorded when the vendored copy was retired.
- **28 lint findings fixed in the four clinical adapters**: 19 unused
  imports removed and 9 one-line `if` statements split. No behaviour change.
- **`ruff.toml` excludes the two reconstructed `*_source.py` records**, which
  do not compile and are kept as they are.

## 2026-12-02 (vendored sentinel_os copy retired)

- **`sentinel_os/` removed** (362 files and one symbolic link), with
  `CONTRIBUTING.md`, `TROUBLESHOOTING.md` and `RECONCILE_HARNESS_PLAN.md`,
  which described only that copy. All are kept verbatim in Graveyard at
  `OBSERVE/2026-12-02-vendored-sentinel_os/`. No root file imported the copy.
- **`VendoredCopyStaysInSync` keeps the root pins only.** It no longer
  checks the eight engine files inside the copy (owner-approved test edit).
- **CI runs only OBSERVE's own suites** (root and `dynamics/`). The copy's
  non-blocking suite, its Redis, Postgres and TLS setup, and the ruff and
  bandit steps that only ever checked the copy are gone. Known gap: root
  code has never been linted (255 ruff findings); see `VENDORED.md`.

## 2026-12-01 (dynamics rebuild added)

- **New `dynamics/` folder** holds the November 2026 generic detector
  rebuild (shared engine plus pediatric and adult configs) and its
  PhysioNet 2019 evaluation tools. Research code, not wired into the root
  engine. See `dynamics/README.md`.
- **Adult config: blood pressure and temperature added as optional
  signals** (SBP at or below 100 mmHg; temperature above 38.0 C). Off by
  default; compared side by side with the original three-vital detector.
- **Engine: optional channels never block scoring.** Default behavior is
  unchanged (checked: identical scores and identical `validate.py`
  output against the previous engine).
- **Evaluation: lead time now counts from the last alarm run before the
  label hour**, reported as a median. The earlier "about 57 hours" figure
  measured from the first crossing in the stay and is withdrawn.
- **CI: new blocking step runs the `dynamics/` tests and self-checks.**

## 2026-08-28 (follow-up, after PR #1)

- **`PARAMETER_SET_VERSION` scope stated honestly.** It attests the named
  module-level calibration constants. It does **not** attest the
  `score += X` risk weights inside the adapter methods, nor the branch
  logic in `ObserveClinicalEngine.evaluate` / `EscalationPolicy` /
  `regime_distribution` / `validate_vitals` — those are attested by the
  source-control revision that produced the build. (An earlier draft of
  this follow-up folded an `inspect.getsource` digest of three classes
  into the version; reverted — it produced a *different* version for
  byte-identical code in a frozen/`.pyc` deployment vs a source checkout,
  which would report phantom drift on every cross-build fingerprint
  replay. Hoisting the genuine tunable weights into named constants is a
  separate deferred follow-up; ~half the adapter literals are structural,
  not tunable, and would overclaim if put in a *parameter* manifest.)
- **`observe_clinical_risk_source.py.broken` deleted.** The flattened,
  non-parsing nominal source (retired to `.broken` in PR #1) is gone —
  nothing imported it; content is in git history.
- Root suite 117 pass; vendored observe/perceive 152 pass.

## 2026-08-28

- **Resilience-fix review round.** Code review of the 2026-08-27 change
  found the validation gate was too blunt. Reworked:
  - A faulted channel is now **masked** to a non-alerting value and the
    remaining channels are still assessed — a `NaN` SpO2 no longer
    suppresses a real `HR=210`.
  - The fault is overlaid as a **WARNING floor that never downgrades**
    the patient's tracked regime (a sensor dropout on a CRITICAL patient
    stays CRITICAL), routes escalation through the 300 s cooldown (no
    page-storm on a flapping lead), and floors `risk_score` to match the
    forced regime (an unassessable patient can't be sorted to the bottom
    of a risk-ranked ward).
  - `VITALS_PHYSICAL_BOUNDS` widened to sensor-plausibility only —
    clinically extreme but real values (profound hypothermia ~20 °C,
    infant SVT ~300 bpm) are assessed, not rejected.
  - `compute_decision_fingerprint()` is now **called by `evaluate()`** and
    stored on the verdict and in the audit entry (it was defined but
    unwired). New `FusedVerdict` fields: `decision_fingerprint`,
    `unassessable`.
  - `EscalationPolicy` is constructed with the declared
    `ESCALATION_*` constants explicitly; the `PARAMETER_SET` scope note
    now states what the version does and does not attest.
  - A **second review round** found the overlay still fed masked data
    through the stateful `EscalationPolicy` (corrupting/stalling the
    real-signal dwell state), masked delta-channels injected a synthetic
    improving trend, the risk floor was skipped on hold calls, a transient
    fault permanently bumped the tracked regime, and `PARAMETER_SET`
    aliased mutable module dicts. Reworked: on a fault with no
    valid-channel emergency the policy is **frozen** (not evaluated with
    masked data); faulted channels also drop their trend-context keys;
    the risk floor uses an explicit `REGIME_RISK_FLOOR` map applied every
    call; fault-escalation dedup moved to engine-level per-patient state;
    `PARAMETER_SET` is a `deepcopy` snapshot.
  - A **third review round**: the fault path is now fully frozen on the
    bypass branch too (it was still writing `policy.current_regime` from a
    masked-data distribution); `_patient_entropy` is no longer overwritten
    by a fault reading (it drives heavy-engine selection); and the
    repo-root `pytest.ini` was removed — it was silently changing the
    vendored `sentinel_os` CI suite's rootdir/import-mode. The root suite
    is now named explicitly in the CI step instead.
  - `test_observe_invariants.py` grew 23 → 41 tests. Full: 117 root pass,
    152 vendored observe/perceive pass, ruff clean.

## 2026-08-27

- **Resilience-candidate assessment + findings fixed** — the "URE /
  IntegratedResilienceOrchestrator" candidate was investigated and
  **rejected** (another, weaker implementation of capabilities OBSERVE
  already has; see `RESILIENCE_INTEGRATION_ASSESSMENT.md`). Three fixes
  the investigation surfaced were applied:
  - **Canonical source adopted.** `observe_consolidated.py` is now an
    OBSERVE-owned file at the repo root (was only a vendored copy under
    `sentinel_os/`). The flattened, non-parsing
    `observe_clinical_risk_source.py` is retired to `.broken`.
  - **Input validation restored (T-2/T-6).** The consolidated engine did
    NO vital validation — a `NaN`/out-of-range vital fused to a confident
    `STABLE`. `validate_vitals` + `VITALS_PHYSICAL_BOUNDS` ported back
    from the retired source; `evaluate()` now returns a `WARNING` verdict
    carrying `validation_faults` (never `STABLE`) and audits the
    rejection.
  - **Parameter-set provenance (I-3).** Calibration constants are hoisted
    to a named surface and declared in `PARAMETER_SET`;
    `PARAMETER_SET_VERSION` (its SHA-256) is stamped on every
    `FusedVerdict` and folded into every audit entry.
    `compute_decision_fingerprint()` gives a deterministic, wall-clock-free
    decision hash for replay / drift detection.
  - New `test_observe_invariants.py` — 23 property tests (OBSERVE's first
    repo-owned invariant suite) locking out the candidate's failure modes.
    Full: 99 passed (76 existing + 23 new); vendored `sentinel_os` suite
    still 82 passed.

## 2026-07-24

- **C2 dimension 4: statistical outcome-equity** — the fourth C2
  bias-identification dimension, unbuilt until now, is real: a
  COHORT-level four-fifths-rule disparate-impact checker
  (`regulatory_checks.check_statistical_outcome_equity`), a sealed
  channel for protected-characteristic data completely walled off from
  the live judgment path (`sealed_demographic_channel.py` — new table,
  new role, no grant to `ledger_reader`, ever), and a real BISG
  estimator (`bisg_estimator.py`) reproducing CFPB's own published
  methodology over live Census geocoding/ACS data plus the actual 2010
  Census surname list — never a fabricated estimate; any unreachable
  data source makes the whole estimate INDETERMINATE. `RegulationCheckProfile`
  gains `consent_model` (`opt_in_required` default, or
  `opt_out_permitted`). `CFPBRegBLens.c2_rollup()` can now genuinely
  reach `PASS`, not just `FLAG`/`INDETERMINATE`, when a caller supplies
  an already-computed dimension-4 result for a cohort — automatic
  cohort assembly is not built this session.

## 2026-07-23

- **Cassette kernel/capability split** — the cassette contract is no
  longer IVR-shaped. A minimal domain-blind KERNEL (identity, typed
  parameter declarations, `judge(episode)` / `explain(episode)`) plus
  four opt-in CAPABILITY modules (`telephony_ingest`,
  `routing_topology`, `rl`, `self_healing`), each owning its own
  parameters and methods. A cassette declares a `CAPABILITIES`
  manifest; load-time validation checks kernel + the union of enabled
  capabilities, and **rejects any parameter owned by a disabled
  capability** — the anti-placeholder rule. Schema `2.0.0`; snapshots
  now record the manifest.
- **Episode ground-truth record** (`episode.py`) — kernel-level record
  of requested vs. actual outcome with two enforced invariants: a
  reason is owed on ANY outcome mismatch (paid-but-reduced counts,
  not just formal denials), and the actor's self-report is always
  cross-checked against the observed record (twin posture), with
  divergences surfaced ahead of the cassette's own factors in every
  explanation. No judgment path admits an unvalidated episode.
- **Banking cassette is honest now** — declares
  routing + rl + self_healing only; the three flagged placeholder
  `twilio_*` thresholds are gone (validation would now refuse them),
  and its judgment moved to the kernel surface with arithmetic
  unchanged. Consequence: banking is refused by the telephony
  pipelines at the door (legible capability error at construction)
  instead of pretending Twilio-readiness it never had.
- **IVR is the reference implementation** — enables all four
  capabilities; kernel `judge` proven arithmetically identical to the
  legacy `score_outcome_quality` by an equivalence sweep. Version
  `2.0.0` (identity, not behavior: the code hash changed, and binding
  enforcement correctly refuses a changed hash under an old version).
- **Engines guard their doors** — `SentinelCore`, `CassetteHarness`,
  `IcebergProductionHarness` (construction and swap), and Twilio
  ingest each refuse a cassette missing the capabilities they read,
  at construction rather than mid-call.
- **Pre-existing defect fixed** — `serialize_cassette_for_ledger`
  duplicated the snapshot serialization and had silently drifted from
  `GovernanceParameters.snapshot()`; it now delegates to the single
  source of truth.
- Full suite: 307 passed (279 baseline + 28 new proof tests, including
  a kernel-only cassette with zero telephony surface that loads,
  validates, and judges — the shape a hiring cassette starts from).

## 2026-07-22

- **Phase 2 merged** — closed 6 of 7 Known Limitations: cassette
  version binding, code-hash coverage, structural injection defense,
  model identity per decision, decision supersession, authorizing
  identity. See `COMPLIANCE.md` and `PHASE2_MIGRATION_NOTES.md`.
- **ICEBERG_LEDGER_RUNTIME_USER made fail-closed** — the app no longer
  boots with a privileged database credential, even by accident. See
  `governance/README.md`.
- **docker-compose fixed end-to-end** — the runtime-user fix above
  would have broken `docker-compose up` (no fallback credential to
  silently use); fixed via self-provisioning instead of just patching
  the compose file. Also fixed a separate, pre-existing startup race
  (`iceberg-main` could start before Postgres was actually ready to
  accept connections).
- **CI corrected** — `tests.yml` previously only ran the `Tests/`
  subdirectory (27 of 37 test files) and had no Redis service at all.
  Now runs the full suite; `test_twin_live.py` is explicitly excluded
  (needs infrastructure — 3 OS identities, real TLS PKI between them —
  not yet reconstructed in CI) rather than silently skipped.
- **Full stack verified live** — real Postgres ledger, real fail-closed
  credential behavior, a governed call correctly blocked with no
  governor configured, and an independently-verified 25-entry hash
  chain, all confirmed running end-to-end.
