"""End-to-end workflow tests: state machine, approval rules, idempotency, verification."""

from datetime import date

import pytest

from freight_exceptions.workflow import (
    ApprovalError,
    Case,
    InvalidTransition,
    MockToolServer,
    State,
    approve,
    execute,
    investigate,
    load_scenario,
    propose,
    verify,
)


@pytest.fixture
def scenario(scenario_dir):
    return load_scenario(scenario_dir)


@pytest.fixture
def case(scenario, rates, data_dir):
    c = Case("CASE-T", scenario["shipment"]["container_no"], "CUSTOMS_HOLD")
    investigate(c, scenario, rates, data_dir / "tariff_tree_subset.json", date(2026, 10, 7))
    propose(c, scenario)
    return c


def idx(case, action_type):
    return [a.action_type for a in case.proposal.actions].index(action_type)


def test_reaches_awaiting_approval_with_expected_actions(case):
    assert case.state == State.AWAITING_APPROVAL
    types = [a.action_type for a in case.proposal.actions]
    assert types == [
        "request_bl_correction",
        "correct_entry_classification",
        "send_dd_dispute",
        "update_erp_status",
    ]
    assert str(case.proposal.money_at_risk["demurrage_accrued"]) == "1000.00"


def test_customs_action_needs_licensed_broker(case):
    i = idx(case, "correct_entry_classification")
    with pytest.raises(ApprovalError):
        approve(case, i, "alice", "coordinator")
    with pytest.raises(ApprovalError):
        approve(case, i, "bob", "licensed_broker")  # no licence id
    approve(case, i, "bob", "licensed_broker", licence_id="BRK-1")


def test_payload_change_after_approval_is_refused(case):
    i = idx(case, "update_erp_status")
    approve(case, i, "alice", "coordinator")
    case.proposal.actions[i].payload["status"] = "CLEARED"  # tampering
    with pytest.raises(ApprovalError):
        execute(case, MockToolServer())


def test_timeout_after_write_never_duplicates(case):
    for i, a in enumerate(case.proposal.actions):
        approve(
            case,
            i,
            "x",
            a.required_role,
            licence_id="BRK-1" if a.risk == "regulated_write" else None,
        )
    tools = MockToolServer(timeout_after_apply={"send_dd_dispute"})
    execute(case, tools)
    assert len(tools.applied) == 4  # exactly one write per action
    assert (
        case.executions[idx(case, "send_dd_dispute")]["status"] == "applied_confirmed_after_timeout"
    )
    verify(case, tools)
    assert case.state == State.RESOLVED
    assert case.audit.verify()[0]


def test_replaying_execution_is_idempotent(case):
    approve(case, idx(case, "update_erp_status"), "alice", "coordinator")
    tools = MockToolServer()
    execute(case, tools)
    key = next(iter(case.executions.values()))["key"]
    again = tools.execute(
        "update_erp_status", case.proposal.actions[idx(case, "update_erp_status")].payload, key
    )
    assert again["status"] == "already_applied"
    assert len(tools.applied) == 1


def test_illegal_transition(case):
    with pytest.raises(InvalidTransition):
        case.move(State.RESOLVED)


def test_missing_document_waits(scenario, rates, data_dir):
    scenario["documents"] = [d for d in scenario["documents"] if d.doc_type != "house_bl"]
    c = Case("CASE-W", "MSCU8849201", "CUSTOMS_HOLD")
    investigate(c, scenario, rates, data_dir / "tariff_tree_subset.json", date(2026, 10, 7))
    assert c.state == State.WAITING_DOCS
    assert c.context["missing_docs"] == ["house_bl"]
