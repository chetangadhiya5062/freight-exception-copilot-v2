"""End-to-end workflow tests: state machine, approval rules, idempotency, verification."""

import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from freight_exceptions.rates import RateTable  # noqa: E402
from freight_exceptions.workflow import (  # noqa: E402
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

DATA = ROOT / "data"


def fresh_case():
    sc = load_scenario(DATA / "scenario_mscu8849201")
    case = Case("CASE-T", sc["shipment"]["container_no"], "CUSTOMS_HOLD")
    investigate(
        case,
        sc,
        RateTable.load(DATA / "rates.json"),
        DATA / "tariff_tree_subset.json",
        date(2026, 10, 7),
    )
    propose(case, sc)
    return case, sc


def idx(case, action_type):
    return [a.action_type for a in case.proposal.actions].index(action_type)


class TestWorkflow(unittest.TestCase):
    def test_reaches_awaiting_approval_with_expected_actions(self):
        case, _ = fresh_case()
        self.assertEqual(case.state, State.AWAITING_APPROVAL)
        types = [a.action_type for a in case.proposal.actions]
        self.assertEqual(
            types,
            [
                "request_bl_correction",
                "correct_entry_classification",
                "send_dd_dispute",
                "update_erp_status",
            ],
        )
        self.assertEqual(str(case.proposal.money_at_risk["demurrage_accrued"]), "1000.00")

    def test_customs_action_needs_licensed_broker(self):
        case, _ = fresh_case()
        i = idx(case, "correct_entry_classification")
        with self.assertRaises(ApprovalError):
            approve(case, i, "alice", "coordinator")
        with self.assertRaises(ApprovalError):
            approve(case, i, "bob", "licensed_broker")  # no licence id
        approve(case, i, "bob", "licensed_broker", licence_id="BRK-1")

    def test_payload_change_after_approval_is_refused(self):
        case, _ = fresh_case()
        i = idx(case, "update_erp_status")
        approve(case, i, "alice", "coordinator")
        case.proposal.actions[i].payload["status"] = "CLEARED"  # tampering
        with self.assertRaises(ApprovalError):
            execute(case, MockToolServer())

    def test_timeout_after_write_never_duplicates(self):
        case, _ = fresh_case()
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
        self.assertEqual(len(tools.applied), 4)  # exactly one write per action
        self.assertEqual(
            case.executions[idx(case, "send_dd_dispute")]["status"],
            "applied_confirmed_after_timeout",
        )
        verify(case, tools)
        self.assertEqual(case.state, State.RESOLVED)
        self.assertTrue(case.audit.verify()[0])

    def test_replaying_execution_is_idempotent(self):
        case, _ = fresh_case()
        approve(case, idx(case, "update_erp_status"), "alice", "coordinator")
        tools = MockToolServer()
        execute(case, tools)
        key = next(iter(case.executions.values()))["key"]
        again = tools.execute(
            "update_erp_status", case.proposal.actions[idx(case, "update_erp_status")].payload, key
        )
        self.assertEqual(again["status"], "already_applied")
        self.assertEqual(len(tools.applied), 1)

    def test_illegal_transition(self):
        case, _ = fresh_case()
        with self.assertRaises(InvalidTransition):
            case.move(State.RESOLVED)

    def test_missing_document_waits(self):
        sc = load_scenario(DATA / "scenario_mscu8849201")
        sc["documents"] = [d for d in sc["documents"] if d.doc_type != "house_bl"]
        case = Case("CASE-W", "MSCU8849201", "CUSTOMS_HOLD")
        investigate(
            case,
            sc,
            RateTable.load(DATA / "rates.json"),
            DATA / "tariff_tree_subset.json",
            date(2026, 10, 7),
        )
        self.assertEqual(case.state, State.WAITING_DOCS)
        self.assertEqual(case.context["missing_docs"], ["house_bl"])


if __name__ == "__main__":
    unittest.main()
