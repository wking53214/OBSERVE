"""What OBSERVE's root tests cover, and what they deliberately do not.

The repository root mixes live modules with kept records: reconstructions that
do not compile and a source that needs a module this repository does not have.
A suite that stayed quiet about the difference would let "the root suite
passes" read as though it covered every root module. So the boundary is
declared here, and a root Python file that lands in none of the three lists
fails this test until somebody decides which it is. A root test file that no CI
step runs fails here too.

The pattern comes from EDDP's Tests/test_coverage_boundary.py (buried in
Graveyard, eddp/2026-10-09-full-retirement), adapted: OBSERVE has a third
population, live modules no test reaches, declared as a known gap rather than
hidden. dynamics/ is out of scope: CI runs its whole suite in its own step.
Stdlib only.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"

# Live and reached by at least one root test, directly or through an import.
UNDER_TEST = frozenset({
    "cassette.py",
    "clinical_capacity_orchestration_adapter.py",
    "clinical_governance_ledger_adapter.py",
    "clinical_settings.py",
    "clinical_signal_validator_adapter.py",
    "clinician_review.py",
    "cns_connector.py",
    "governance_contracts.py",
    "kalman_trajectory.py",
    "log_redaction.py",
    "logic_stamp.py",
    "observe_clinical_risk_adapter.py",
    "observe_consolidated.py",
    "observe_engine_gate.py",
    "pediatric_cassette.py",
    "perceive_policy_enforcement_adapter.py",
})

# Live (they import) but no root test reaches them. Empty since 2027-01-02, when
# test_clinical_adapters.py reached the last three. A live module added without a
# test goes here, and into the README, until it has one.
NOT_UNDER_TEST = frozenset()

# Kept records. They do not import (README, clinical row; ruff.toml) and
# nothing may import them. If one starts importing, decide whether it is live.
RECORDS = frozenset({
    "clinical_capacity_orchestration_source.py",
    "clinical_governance_ledger_source.py",
    "perceive_policy_enforcement_source.py",
})


def _root_python_files():
    return sorted(p.name for p in ROOT.glob("*.py"))


def _root_tests():
    return [name for name in _root_python_files() if name.startswith("test_")]


def _root_imports(name):
    """Root modules this file imports by name, or None if it does not parse."""
    try:
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"), filename=name)
    except SyntaxError:
        return None
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    modules = {n[:-3] for n in _root_python_files()}
    return {m + ".py" for m in found & modules}


def _reached_by_tests():
    reached, todo = set(), list(_root_tests())
    while todo:
        for dep in _root_imports(todo.pop()) or ():
            if dep not in reached:
                reached.add(dep)
                todo.append(dep)
    return reached


def test_every_root_python_file_is_classified():
    """The point of the whole file: no root Python is unaccounted for."""
    declared = UNDER_TEST | NOT_UNDER_TEST | RECORDS
    unclassified = set(_root_python_files()) - set(_root_tests()) - declared
    assert not unclassified, (
        "these root files are in none of UNDER_TEST, NOT_UNDER_TEST or RECORDS: "
        f"{sorted(unclassified)}")
    missing = declared - set(_root_python_files())
    assert not missing, f"declared but no longer present: {sorted(missing)}"


def test_under_test_is_exactly_what_the_root_tests_reach():
    """Keeps both lists honest: a module stops counting as covered when its last
    test goes, and a gap closes in this file when a test starts reaching it."""
    assert _reached_by_tests() - RECORDS == UNDER_TEST


@pytest.mark.parametrize("name", sorted(UNDER_TEST | NOT_UNDER_TEST))
def test_live_modules_import_by_name(name):
    __import__(name[:-3])


@pytest.mark.parametrize("name", sorted(RECORDS))
def test_records_do_not_import(name):
    """Run in a separate interpreter so a record's partial import leaves this
    process untouched."""
    done = subprocess.run([sys.executable, "-c", f"import {name[:-3]}"], cwd=ROOT,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode != 0, f"{name} now imports; decide whether it is live"


def test_nothing_imports_a_record():
    users = {name: sorted((_root_imports(name) or set()) & RECORDS)
             for name in _root_python_files() if name not in RECORDS}
    assert not {name: deps for name, deps in users.items() if deps}


def test_every_root_test_file_is_run_by_ci():
    """A test file CI never names is a test that never runs. Two did not until
    2026-12-02."""
    named = set(re.findall(r"\btest_\w+\.py\b", WORKFLOW.read_text(encoding="utf-8")))
    assert set(_root_tests()) - named == set()
