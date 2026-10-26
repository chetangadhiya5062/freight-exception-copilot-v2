"""M15.1: the rule that turns the approvals table into the workflow's next move (ADR-037).
Pure function, no Temporal and no database."""

import pytest

from freight_exceptions.case_decision import decide

H = "a" * 64
G = "b" * 64


def acts(n: int) -> list[dict]:
    return [{"index": i, "payload_hash": H} for i in range(n)]


def appr(i: int, decision: str = "approve", h: str = H, revoked: bool = False) -> dict:
    return {"action_index": i, "decision": decision, "payload_hash": h, "revoked": revoked}


def test_no_approvals_keeps_waiting():
    d = decide(acts(2), [])
    assert (d["outcome"], d["decided"], d["of"]) == ("waiting", 0, 2)


def test_one_of_two_decided_keeps_waiting():
    d = decide(acts(2), [appr(0)])
    assert (d["outcome"], d["decided"], d["of"]) == ("waiting", 1, 2)


def test_every_action_approved():
    assert decide(acts(2), [appr(0), appr(1)])["outcome"] == "approved_pending_execution"


def test_one_approved_one_rejected_is_approved_pending_execution():
    assert decide(acts(2), [appr(0), appr(1, "reject")])["outcome"] == "approved_pending_execution"


def test_every_action_rejected():
    assert decide(acts(2), [appr(0, "reject"), appr(1, "reject")])["outcome"] == "rejected"


def test_decided_but_one_missing_is_not_rejected_yet():
    assert decide(acts(2), [appr(0, "reject")])["outcome"] == "waiting"


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_payload_hash_mismatch_escalates_even_with_actions_undecided(decision):
    d = decide(acts(2), [appr(0, decision, h=G)])
    assert d["outcome"] == "escalate"
    assert "action 0" in d["reason"] and "payload" in d["reason"]


def test_revoked_approval_escalates():
    d = decide(acts(2), [appr(0, revoked=True), appr(1)])
    assert d["outcome"] == "escalate" and "revoked" in d["reason"]


def test_approval_of_unknown_action_escalates():
    d = decide(acts(1), [appr(3)])
    assert d["outcome"] == "escalate" and "action 3" in d["reason"]


def test_proposal_without_actions_escalates():
    assert decide([], [])["outcome"] == "escalate"
