# Upstream

OBSERVE is a downstream of three repositories, not an independent codebase.
Before 2026-09-07 it carried stale copies of their files with no record of
where they came from or when they were last synced. This file and
`VENDORED.md` are that record.

| Upstream | Path here | Synced from commit | Sync date |
| --- | --- | --- | --- |
| observe-perceive | `test_observe_consolidated.py` | `717c2e2` | 2026-09-07 |
| observe-perceive | `observe_consolidated.py`, `cassette.py`, `pediatric_cassette.py`, `kalman_trajectory.py`, `governance_contracts.py`, `clinical_settings.py`, `log_redaction.py`, `logic_stamp.py` (root, byte-identical) | `fb8673e` | 2027-01-02 |
| sentinel_os (`sentinel_os/` subtree) | `sentinel_os/` (retired 2026-12-02) | `ddedd12` | 2026-09-07 |
| GSA-815 | `sentinel_os/` (files that live in GSA-815; retired 2026-12-02) | `44ee595` | 2026-09-07 |
| sentinel_os | `sentinel_os/queue_schema.py` (one file; retired 2026-12-02) | `b5d8e78` | 2026-10-29 |

Status note (2026-12-02): the `sentinel_os/` subtree was retired to Graveyard
(`OBSERVE/2026-12-02-vendored-sentinel_os/`), together with `CONTRIBUTING.md`,
`TROUBLESHOOTING.md` and `RECONCILE_HARNESS_PLAN.md`, which described only that
tree. OBSERVE's own code never imported it. observe-perceive is now the only
upstream with files here. The rest of this file is the record as it stood.

Status note (2027-01-02): the root engine files are now observe-perceive `fb8673e` (PR #141).

Status note (2026-12-09): the root engine files were then observe-perceive `cdb4e41` (re-synced 2026-12-04). The table above named `d596262` (2026-11-19) until 2026-12-10; `VENDORED.md` has the current pins and hashes.

What was tried on 2026-09-07 and what it showed:

- Syncing every diverged file from sentinel_os and GSA-815 (51 files) and
  re-running this repository's suite dropped it from 570 passed to 337
  passed: the upstream kernel has moved on to modules this snapshot does not
  carry. Those 51 files were reverted and are marked `diverged` below. They
  cannot be synced file by file; reconciling them means adopting the current
  sentinel_os kernel wholesale (the way GSA-815 does, as a submodule) and
  deleting the copy here.
- Syncing the observe-perceive-derived files inside `sentinel_os/` (the
  engine, PERCEIVE, the clinical governance system, the exporters and their
  tests, plus the modules they now import: `kalman_trajectory`,
  `reserve_control`, `capacity_planning`, `governance_contracts`) collected
  cleanly and was kept.
- The root `observe_consolidated.py` is a **two-way fork**, not a stale copy.
  It defines `compute_decision_fingerprint`, `compute_state_commitment`,
  `PARAMETER_SET`/`PARAMETER_SET_VERSION`, `REGIME_DISTRIBUTION_BANDS` and
  `_canonical_json`, which upstream does not have and which
  `test_observe_invariants.py` (this repository's own 400-line invariants
  suite) depends on. Upstream has `sanitize_context` and the context trust
  boundary, which this copy does not. Overwriting the root copy with upstream
  broke the invariants suite at import, so it was kept as is and is marked
  `diverged`. Reconciliation is upstream-first: port the fingerprint and
  state-commitment work into observe-perceive, then re-sync here.

Status note (2026-11-23): the eight root engine files, and the two that changed (`observe_consolidated.py`, `clinical_settings.py`) in `sentinel_os/` too, are now observe-perceive `8d70b95` (main). This adds the 2026-11-23 evidence-based heart-rate, respiratory-rate and fever limits and the split of the old "child" age group into preschool, school and adolescent (observe-perceive #113, #114). Provisional, not clinically validated; the scoring differences against the old engine were re-measured and are pending clinical review (`docs/ENGINE_RESYNC_DISPOSITIONS.md`).

Status note (2026-11-19): the root engine is observe-perceive `d596262` (re-synced in
OBSERVE PR #35, merged without the clinical review its description asked for; see
`docs/ENGINE_RESYNC_DIFFERENCES.md`). The `sentinel_os/` engine files are the older
`bca7a70` (PR-3) and were deliberately not moved forward. The two copies differ until the
owner decides whether to bring the nested tree forward. The ids `e818659` and `717c2e2`
are from before observe-perceive's history was rewritten (twins `bca7a70` and `59f87b4`).

Rules from here on:

1. A file that exists upstream is changed upstream and re-synced here, never
   edited here. `VENDORED.md` lists every such file and whether it currently
   matches.
2. A file marked `unique` in `VENDORED.md` exists only in this repository.
   209 such files were found; they are candidates for either
   upstreaming or deletion, and they are the reason this repository still
   exists as more than a fork.
3. To re-sync: check out the upstreams beside this repository and run the
   audit's sync script (copy every upstream-present file, run the suite, keep
   the result only if the suite does not regress).
