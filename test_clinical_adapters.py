"""
Tests: the capacity, ledger and policy adapters
===============================================

Until 2027-01-02 no root test reached these three files. The first tests recorded six known gaps as strict expected
failures; the adapters were fixed the same day and the marks removed.
Run: python3 -m pytest test_clinical_adapters.py -v
"""

import json

import pytest

import clinical_capacity_orchestration_adapter as capacity
import clinical_governance_ledger_adapter as ledger
import perceive_policy_enforcement_adapter as policy

CRITICAL = {"patient_id": "P-1", "heart_rate": 168.0, "oxygen_saturation": 83.0}
WARNING = {"patient_id": "P-2", "heart_rate": 90.0, "oxygen_saturation": 85.0}
NORMAL = {"patient_id": "P-3", "heart_rate": 75.0, "oxygen_saturation": 98.0}


# ---------------------------------------------------------------- every adapter: the registration check

@pytest.mark.parametrize("adapter, module", [
    (capacity, "DecisionRoutingModule"),
    (ledger, "SnapshotManagerModule"),
    (policy, "ConsensusEngineModule"),
])
def test_an_unregistered_module_stops_the_run(adapter, module, monkeypatch):
    binder = adapter.CoreOrchestratorBinder()
    assert binder.check_modules_registered() is True
    monkeypatch.setattr(adapter, module, type("NotRegistered", (), {}))
    with pytest.raises(PermissionError, match="Module is not registered: NotRegistered"):
        binder.process({})


# ---------------------------------------------------------------- capacity

def _decide(vitals, utilization=0.5):
    return capacity.CoreOrchestratorBinder().process({"vitals": dict(vitals), "utilization": utilization})


@pytest.mark.parametrize("vitals, regime, score, action", [
    (CRITICAL, "critical", 0.9, "escalate_approved"),
    (WARNING, "warning", 0.5, "escalate_approved"),
    (NORMAL, "stable", 0.0, "continue_monitoring"),
])
def test_capacity_decision_when_there_is_room(vitals, regime, score, action):
    result = _decide(vitals)
    decision = result["final_decision"]
    assert (decision["regime"], decision["risk_score"], decision["action"]) == (regime, score, action)
    assert decision["patient_id"] == vitals["patient_id"]
    summary = json.loads(result["clinical_summary"])
    assert (summary["regime"], summary["final_action"]) == (regime, action)


@pytest.mark.parametrize("vitals, regime", [
    ({"heart_rate": 150.0, "oxygen_saturation": 90.0}, "stable"),
    ({"heart_rate": 150.1, "oxygen_saturation": 90.0}, "warning"),
    ({"heart_rate": 150.0, "oxygen_saturation": 89.9}, "warning"),
    ({"heart_rate": 150.1, "oxygen_saturation": 89.9}, "critical"),
])
def test_capacity_regime_edges(vitals, regime):
    assert _decide(vitals)["observe_verdict"]["regime"] == regime


def test_a_warning_is_deferred_only_above_eighty_percent_utilization():
    assert _decide(WARNING, 0.8)["final_decision"]["action"] == "escalate_approved"
    deferred = _decide(WARNING, 0.81)
    assert deferred["final_decision"]["action"] == "escalation_deferred_capacity"
    assert deferred["final_decision"]["escalation_required"] is True
    assert deferred["governance_verdict"]["evaluated"] is False


def test_a_critical_patient_gets_the_full_set_of_gates():
    assert _decide(CRITICAL)["governance_verdict"]["applied_gates"] == [
        "boundary_gate", "citadel", "fortress", "invariant_validator"]
    assert _decide(WARNING)["governance_verdict"]["applied_gates"] == ["boundary_gate", "citadel"]


def test_an_unapproved_escalation_is_blocked():
    """The adapter's own governance step approves everything, so this reaches the router directly."""
    result = capacity.DecisionRoutingModule().process({
        "observe_verdict": {"escalation_required": True}, "governance_verdict": {"approved": False}})
    assert result["final_decision"]["action"] == "escalate_blocked"


def test_a_critical_patient_is_not_deferred_when_the_site_is_busy():
    result = _decide(CRITICAL, 0.95)
    assert result["final_decision"]["action"] == "escalate_approved"
    assert result["capacity_recommendation"]["exempt"] is True and result["governance_verdict"]["evaluated"] is True


def test_missing_vitals_are_not_called_stable():
    verdict = _decide({})["observe_verdict"]
    assert (verdict["regime"], verdict["escalation_required"]) == ("warning", True)
    assert verdict["validation_faults"] == ["heart_rate=nonfinite", "oxygen_saturation=nonfinite"]


@pytest.mark.parametrize("bad, fault", [
    (float("nan"), "nonfinite"), (float("inf"), "nonfinite"), (None, "nonfinite"), ("", "nonfinite"),
    ("n/a", "nonfinite"), (True, "nonfinite"), ([98], "nonfinite"), (-1, "out_of_range"), (980, "out_of_range"),
])
@pytest.mark.parametrize("name", ["heart_rate", "oxygen_saturation"])
@pytest.mark.parametrize("utilization", [0.5, 0.95])
def test_one_unreadable_vital_is_escalated_even_when_the_site_is_busy(name, bad, fault, utilization):
    result = _decide({**NORMAL, name: bad}, utilization)
    assert result["observe_verdict"]["regime"] == "warning"
    assert result["observe_verdict"]["validation_faults"] == [f"{name}={fault}"]
    assert result["final_decision"]["action"] == "escalate_approved"


@pytest.mark.parametrize("zero", [0, 0.0, "0"])
@pytest.mark.parametrize("utilization", [0.5, 0.95])
def test_a_heart_rate_of_zero_is_escalated_even_when_the_site_is_busy(zero, utilization):
    result = _decide({**NORMAL, "heart_rate": zero}, utilization)
    verdict = result["observe_verdict"]
    assert (verdict["regime"], verdict["escalation_required"]) == ("warning", True)
    assert verdict["triggered_rules"] == ["ZERO_HEART_RATE"] and verdict["validation_faults"] == []
    assert result["final_decision"]["action"] == "escalate_approved"


def test_a_low_but_nonzero_heart_rate_has_no_rule_here():
    """Recorded, not endorsed: where that line belongs is a clinician's decision (docs/CLINICAL_SCORING.md Q4a.2)."""
    assert _decide({**NORMAL, "heart_rate": 20})["observe_verdict"]["regime"] == "stable"


def test_a_number_sent_as_text_is_still_read():
    assert _decide({"heart_rate": "168", "oxygen_saturation": "83"})["observe_verdict"]["regime"] == "critical"


def test_readable_vitals_carry_no_fault():
    result = _decide(NORMAL, 0.95)
    assert result["observe_verdict"]["validation_faults"] == [] and result["capacity_recommendation"]["exempt"] is False


# ---------------------------------------------------------------- ledger

def _transact(binder, event_type, delta, context=None):
    return binder.process({"entity_id": "P-1", "event_type": event_type, "delta": delta,
                           "provenance": {"actor_id": "DOC"}, "current_context": context or {}})


def _replay(binder, since=0):
    return binder.event_store.process({"action": "replay", "entity_id": "P-1", "since_sequence": since})["replayed_events"]


def test_ledger_accepts_numbers_and_replays_events_in_order():
    binder = ledger.CoreOrchestratorBinder()
    for rate in (80, 90, 100):
        assert _transact(binder, "vitals", {"heart_rate": rate})["transaction_result"] == {"accepted": True, "messages": ["OK"]}
    assert [(e["sequence_no"], e["delta"]["heart_rate"]) for e in _replay(binder)] == [(1, 80), (2, 90), (3, 100)]
    assert [e["sequence_no"] for e in _replay(binder, since=2)] == [3]


def test_each_ledger_hash_covers_the_one_before_it():
    binder = ledger.CoreOrchestratorBinder()
    hashes = [json.loads(_transact(binder, "vitals", {"heart_rate": 80})["clinical_summary"])["event_hash"] for _ in range(2)]
    previous = ledger.CanonicalSHA256Hasher.ROOT_HASH
    for event, recorded in zip(_replay(binder), hashes):
        previous = ledger.CanonicalSHA256Hasher().process({"event_data": event, "previous_hash": previous})["computed_hash"]
        assert previous == recorded
    changed = dict(_replay(binder)[0], delta={"heart_rate": 81})
    root = ledger.CanonicalSHA256Hasher.ROOT_HASH
    assert ledger.CanonicalSHA256Hasher().process({"event_data": changed, "previous_hash": root})["computed_hash"] != hashes[0]


def test_ledger_refuses_a_critical_status_with_no_escalation_and_stores_nothing():
    binder = ledger.CoreOrchestratorBinder()
    refused = _transact(binder, "status", {"status": "CRITICAL"})
    assert refused["transaction_result"]["accepted"] is False
    assert "without active escalation log" in refused["transaction_result"]["messages"][0]
    assert "updated_context" not in refused and _replay(binder) == []


def test_ledger_accepts_a_critical_status_after_an_escalation():
    binder = ledger.CoreOrchestratorBinder()
    context = _transact(binder, "escalation", {})["updated_context"]
    accepted = _transact(binder, "status", {"status": "CRITICAL"}, context)
    assert accepted["transaction_result"]["accepted"] is True
    assert accepted["updated_context"] == {"escalation_logged": True, "critical_status": "CRITICAL"}


def test_ledger_refuses_an_unknown_event_type_and_stores_nothing():
    binder = ledger.CoreOrchestratorBinder()
    with pytest.raises(ValueError, match="Unsupported event type: billing"):
        _transact(binder, "billing", {})
    assert _replay(binder) == []


def test_editing_a_replayed_event_does_not_change_the_ledger():
    binder = ledger.CoreOrchestratorBinder()
    _transact(binder, "vitals", {"heart_rate": 80})
    _replay(binder)[0]["delta"]["heart_rate"] = 999
    assert _replay(binder)[0]["delta"]["heart_rate"] == 80


def test_editing_the_provenance_afterwards_does_not_change_the_ledger():
    binder, provenance = ledger.CoreOrchestratorBinder(), {"actor_id": "DOC"}
    binder.process({"entity_id": "P-1", "event_type": "vitals", "delta": {}, "provenance": provenance})
    provenance["actor_id"] = "SOMEONE_ELSE"
    assert _replay(binder)[0]["provenance"]["actor_id"] == "DOC"


def test_editing_the_committed_event_does_not_change_the_ledger():
    store = ledger.EventStoreModule()
    done = store.process({"entity_id": "P-1", "event_type": "vitals", "delta": {"heart_rate": 80}})
    done["committed_event"]["delta"]["heart_rate"] = 999
    assert store.process({"action": "replay", "entity_id": "P-1"})["replayed_events"][0]["delta"] == {"heart_rate": 80}


# ---------------------------------------------------------------- policy

def _request(**changes):
    request = {"request_id": "REQ-1", "request_type": "escalate_patient", "actor_id": "DR-1",
               "context": {"justification": "Severe acute symptoms."}}
    request.update(changes)
    return request


def test_policy_approves_a_complete_request():
    result = policy.CoreOrchestratorBinder().process({"request": _request()})
    assert result["consensus"]["approved"] is True and result["consensus"]["violating_gates"] == []
    assert result["consensus"]["confidence"] == pytest.approx((0.95 * 0.85 * 0.92 * 0.88) ** 0.25)
    assert result["event_record"]["details"] == {"approved": True}


@pytest.mark.parametrize("changes, gate", [
    ({"request_id": ""}, "boundary_gate"),
    ({"request_type": "delete_everything"}, "boundary_gate"),
    ({"context": {"justification": "too short"}}, "citadel"),
    ({"context": {"justification": "Severe acute symptoms.", "bypass_approval": True}}, "fortress"),
    ({"context": {"justification": "Severe acute symptoms.", "operation_count_today": 51}}, "sentinel"),
])
def test_one_failing_gate_refuses_the_request(changes, gate):
    result = policy.CoreOrchestratorBinder().process({"request": _request(**changes)})
    assert result["consensus"]["approved"] is False and result["consensus"]["violating_gates"] == [gate]
    assert result["event_record"]["details"] == {"approved": False}


def test_policy_gate_edges_are_allowed():
    context = {"justification": "ten chars.", "operation_count_today": 50}
    assert policy.CoreOrchestratorBinder().process({"request": _request(context=context)})["consensus"]["approved"] is True


def test_no_gate_results_is_a_refusal():
    consensus = policy.ConsensusEngineModule().process({"gate_results": []})["consensus"]
    assert consensus == {"approved": False, "confidence": 0.0, "violating_gates": ["no_gate_outputs"]}


def test_each_policy_audit_entry_names_the_one_before_it():
    binder = policy.CoreOrchestratorBinder()
    for number in range(3):
        binder.process({"request": _request(request_id=f"REQ-{number}")})
    entries = binder.audit_ledger.entries
    assert [e["request_snapshot"]["request_id"] for e in entries] == ["REQ-0", "REQ-1", "REQ-2"]
    assert [e["previous_hash"] for e in entries[1:]] == [e["immutable_hash"] for e in entries[:-1]]
    assert len({e["immutable_hash"] for e in entries}) == 3


def test_editing_a_request_afterwards_does_not_change_its_audit_entry():
    binder, request = policy.CoreOrchestratorBinder(), _request()
    binder.process({"request": request})
    request["request_type"] = "export_data"
    assert binder.audit_ledger.entries[0]["request_snapshot"]["request_type"] == "escalate_patient"


def test_editing_the_policy_result_does_not_change_what_was_stored():
    binder = policy.CoreOrchestratorBinder()
    result = binder.process({"request": _request()})
    result["consensus"]["approved"] = False
    result["audit_entry"]["request_snapshot"]["request_type"] = "export_data"
    result["event_record"]["details"]["approved"] = False
    (entry,), (event,) = binder.audit_ledger.entries, binder.event_store.events
    assert entry["consensus"]["approved"] is True and entry["request_snapshot"]["request_type"] == "escalate_patient"
    assert event["details"] == {"approved": True}
