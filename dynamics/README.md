# dynamics: generic detector rebuild

Status: research code. Not a clinical tool. Not wired into the OBSERVE engine at the repo root.

This folder holds the November 2026 rebuild of OBSERVE/PERCEIVE as one domain-neutral streaming detector with thin domain configs:

| File | What it is |
|---|---|
| `dynamics_core.py` | The shared engine: artifact suppression, trend window, smoothing, deviation energy plus rule fusion, calibration, drift, debounced alarms, hash-chained audit ledger. |
| `herald.py` | Pediatric config. (Not related to the HERALD repo; the name predates it.) |
| `adult_config.py` | Adult ICU config used to test the engine on PhysioNet 2019 sepsis data. |
| `physionet_loader.py` | Reads PhysioNet 2019 `.psv` files. Skips damaged rows. |
| `eval_physionet.py` | Runs the adult config over a cohort and prints the early-warning results. |
| `validate.py` | Synthetic pediatric self-check. |
| `test_*.py` | Tests. Run `python -m pytest -q` from this folder. |

## Real-data result so far

On 500 PhysioNet 2019 training subjects (45 septic, 455 not), the three-vital adult config (heart rate, breathing rate, oxygen) scored 73% sensitivity and about 10% specificity at threshold 0.7. Changing the rule weights did not change that. At threshold 0.7 the counts were TP/FP/TN/FN 33/410/45/12 (sensitivity 33/45, specificity 45/455, PPV 7%). Run by the owner in Colab on 2026-06-23 with `eval_physionet.py <training folder> 500` on the PhysioNet/CinC Challenge 2019 training data; the console output was pasted into a chat and no results file was saved. Two caveats: that run used an earlier version of these scripts that is not in this repository, and the committed version has not been rerun on real data. The earlier "about 57 hours" lead time from that run is not reliable; see below.

## What changed in this version

- **Blood pressure and temperature are available as optional signals.** They follow the clinician-supplied criteria: systolic pressure at or below 100 mmHg (qSOFA) and temperature above 100.4 F, which is 38.0 C (SIRS). The default detector is unchanged. The new signals switch on only when a signal set names them.
- **Optional channels never block scoring.** Before, the engine waited until every channel had at least 3 readings in the window. A sparsely charted channel like temperature would have silenced the detector. Optional channels now add evidence when present and are skipped when missing. A missing reading is not carried forward.
- **Lead time is measured honestly.** It now counts from the start of the last alarm run before the label hour, not from the first crossing anywhere in the stay. It is reported as a median, with the share of caught patients whose alarm was still on at the label hour.
- **Per-hour false alarms are reported.** `FA hrs` is the share of non-septic patient-hours spent above threshold, next to the per-patient specificity.
- **Signal sets are compared side by side.** Each run prints results for `base`, `sbp` and `sbp_temp` on the same subjects. Each set adds one signal, so each signal's effect can be read row by row.

## Rerun on real data

Point the evaluation at the PhysioNet training folder, the same way as the June run, with an optional subject limit. It prints one table per signal set, then the side-by-side comparison.

## Known limits

- In the current design every signal can only add evidence, never subtract it. A new signal is therefore likely to raise sensitivity and lower specificity. Improving specificity probably needs a rule that requires several criteria to agree (as SIRS requires 2 or more). That is an open design decision.
- The new channel settings are provisional starting values, not tuned on real data.
- The synthetic results printed by the self-test show only that the code runs. They say nothing about real performance.
