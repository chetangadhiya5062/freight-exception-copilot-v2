"""M15.2: the execute activities, one by one, on the real (throwaway) Postgres and the durable
mock target. No Temporal, no model, no network. The workflow and crash tests are in
test_case_workflow.py and test_case_crash.py."""

import asyncio
import dataclasses
import itertools
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session
from temporalio.testing import ActivityEnvironment

from freight_exceptions.audit import canonical, sha256
from freight_exceptions.case_activities import CaseActivities
from freight_exceptions.case_execute import DurableTarget, ExecuteActivities
from freight_exceptions.mcp_servers import terminal_server, tms_server
from freight_exceptions.modelio import FakeBackend
from freight_exceptions.orm import ApprovalRow, AuditEventRow, ExecutionRow, OutboxRow
from freight_exceptions.repositories import (
    ApprovalRepository,
    CaseRepository,
    ProposalRepository,
    RateRepository,
)
from freight_exceptions.timeline import fetch
from freight_exceptions.workflow import idempotency_key

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "m14_agent"
SCENARIO = "scenario_zxou8849202"
_refs = itertools.count(1)


class Setup:
    def __init__(self, engine, data_dir):
        self.engine = engine
        self.target = DurableTarget(lambda: engine)
        self.ex = ExecuteActivities(engine, self.target)
        self.acts = CaseActivities(
            engine, data_dir, tms_server(FIX), terminal_server(FIX), FakeBackend(), self.ex
        )
        with Session(engine) as s:
            if not s.scalar(sa.text("select count(*) from rates")):
                RateRepository(s).import_json(data_dir / "rates.json")
                s.commit()

    def case(self, approve=(0, 1, 2, 3), reject=()):
        ref = f"EX-{next(_refs):04d}"
        t = self.acts.triage({"case_ref": ref, "scenario": SCENARIO, "as_of": None})
        rec = asyncio.run(fetch(self.acts.tms, self.acts.terminal, t["container_no"])).to_dict()
        env = ActivityEnvironment()
        env.info = dataclasses.replace(env.info, workflow_id=ref)
        env.run(self.acts.propose, t, rec)
        with Session(self.engine) as s:
            row = CaseRepository(s).get(ref)
            prop = ProposalRepository(s).latest(row.id)
            for i, a in enumerate(prop.actions):
                if i in approve or i in reject:
                    role = a["required_role"]
                    ApprovalRepository(s).add(
                        prop.id,
                        i,
                        approver=f"user-{role}",
                        role=role,
                        decision="approve" if i in approve else "reject",
                        payload_hash=sha256(canonical(a["payload"])),
                        licence_id="BRK-TEST-0001" if role == "licensed_broker" else None,
                    )
            s.commit()
        return ref

    def rows(self, model, ref, **where):
        with Session(self.engine) as s:
            case = CaseRepository(s).get(ref)
            q = sa.select(model)
            if model is OutboxRow:
                q = q.where(OutboxRow.case_id == case.id)
            else:
                q = q.join(ApprovalRow, ApprovalRow.id == ExecutionRow.approval_id).where(
                    ApprovalRow.proposal_id == ProposalRepository(s).latest(case.id).id
                )
            return list(s.scalars(q))

    def state(self, ref):
        with Session(self.engine) as s:
            return CaseRepository(s).get(ref).state

    def audit(self, ref, event):
        with Session(self.engine) as s:
            case = CaseRepository(s).get(ref)
            return [
                e.data
                for e in s.scalars(
                    sa.select(AuditEventRow)
                    .where(AuditEventRow.case_id == case.id, AuditEventRow.event == event)
                    .order_by(AuditEventRow.seq)
                )
            ]


@pytest.fixture
def su(race_engine, data_dir):
    return Setup(race_engine, data_dir)


def items_of(su, ref):
    return su.ex.begin_execute(ref)


# ------------------------------------------------------------ begin_execute


def test_begin_execute_writes_one_outbox_row_per_approved_action_and_moves_the_case(su):
    ref = su.case(approve=(0, 1, 3), reject=(2,))
    assert su.state(ref) == "AWAITING_APPROVAL"
    items = items_of(su, ref)
    assert [i["action_index"] for i in items] == [0, 1, 3]
    assert {i["status"] for i in items} == {"pending"}
    assert su.state(ref) == "EXECUTING"
    rows = su.rows(OutboxRow, ref)
    assert len(rows) == 3 and {r.status for r in rows} == {"pending"}
    for r, i in zip(rows, items, strict=True):
        assert r.idempotency_key == i["key"] and r.payload_hash == i["payload_hash"]
    assert su.rows(ExecutionRow, ref) == []  # nothing sent, no execution row yet
    assert su.audit(ref, "state_change")[-1]["to"] == "EXECUTING"


def test_begin_execute_keys_are_the_deterministic_idempotency_keys(su):
    ref = su.case()
    with Session(su.engine) as s:
        prop = ProposalRepository(s).latest(CaseRepository(s).get(ref).id)
        expect = [idempotency_key(ref, a["action_type"], a["payload"]) for a in prop.actions]
    assert [i["key"] for i in items_of(su, ref)] == expect


def test_begin_execute_twice_adds_nothing(su):
    ref = su.case()
    first = items_of(su, ref)
    again = items_of(su, ref)
    assert again == first
    assert len(su.rows(OutboxRow, ref)) == 4
    assert [e["to"] for e in su.audit(ref, "state_change") if e["to"] == "EXECUTING"] == [
        "EXECUTING"
    ]


def test_begin_execute_is_one_transaction(su, monkeypatch):
    ref = su.case()

    def boom(*a, **k):
        raise RuntimeError("database went away before the commit")

    monkeypatch.setattr(ExecuteActivities, "_move", boom)
    with pytest.raises(RuntimeError):
        su.ex.begin_execute(ref)
    assert su.rows(OutboxRow, ref) == []  # the outbox rows rolled back with the state change
    assert su.state(ref) == "AWAITING_APPROVAL"


def test_begin_execute_refuses_an_undecided_case(su):
    ref = su.case(approve=(0,))
    with pytest.raises(ValueError, match="waiting"):
        su.ex.begin_execute(ref)
    assert su.rows(OutboxRow, ref) == [] and su.state(ref) == "AWAITING_APPROVAL"


def test_begin_execute_refuses_a_revoked_approval(su):
    ref = su.case()
    with Session(su.engine) as s:
        prop = ProposalRepository(s).latest(CaseRepository(s).get(ref).id)
        ApprovalRepository(s).revoke(ApprovalRepository(s).get(prop.id, 0).id, "tester")
        s.commit()
    with pytest.raises(ValueError, match="revoked"):
        su.ex.begin_execute(ref)
    assert su.rows(OutboxRow, ref) == []


# ------------------------------------------------------------ execute_action


def test_execute_action_sends_once_and_records_it(su):
    ref = su.case()
    item = items_of(su, ref)[0]
    out = su.ex.execute_action(item)
    assert out["result"] == "applied"
    assert su.target.receipts(item["key"]) == 1
    (ob,) = [r for r in su.rows(OutboxRow, ref) if r.id == item["outbox_id"]]
    assert ob.status == "done" and ob.done_at is not None
    (ex,) = [e for e in su.rows(ExecutionRow, ref) if e.idempotency_key == item["key"]]
    assert ex.status == "applied" and ex.result["ref"] == out["ref"]
    assert ex.action_type == item["action_type"]


def test_execute_action_again_never_reaches_the_target(su):
    ref = su.case()
    item = items_of(su, ref)[0]
    first = su.ex.execute_action(item)
    again = su.ex.execute_action(item)
    assert again == first
    assert su.target.receipts(item["key"]) == 1


def test_target_accepted_but_our_database_never_recorded_it(su):
    """The crash window: the target committed, our execution row is still pending."""
    ref = su.case()
    item = items_of(su, ref)[0]
    with Session(su.engine) as s:
        appr = s.get(ApprovalRow, item["approval_id"])
        from freight_exceptions.repositories import ExecutionRepository

        ExecutionRepository(s).add_pending(
            appr.id, item["action_type"], "x", item["key"], appr.payload_hash
        )
        s.commit()
        payload = (
            ProposalRepository(s)
            .latest(CaseRepository(s).get(ref).id)
            .actions[item["action_index"]]["payload"]
        )
    su.target.execute(item["action_type"], payload, item["key"])  # accepted by the target
    assert su.target.receipts(item["key"]) == 1
    assert su.ex.check_status(item)["result"] == "applied"  # found by the status check
    assert su.target.receipts(item["key"]) == 1  # nothing was sent again
    (ex,) = [e for e in su.rows(ExecutionRow, ref) if e.idempotency_key == item["key"]]
    assert ex.status == "applied"


def test_pending_row_but_target_does_not_know_the_key_sends_again_once(su):
    """The other crash window: the pending row was committed, the send never happened."""
    ref = su.case()
    item = items_of(su, ref)[0]
    with Session(su.engine) as s:
        appr = s.get(ApprovalRow, item["approval_id"])
        from freight_exceptions.repositories import ExecutionRepository

        ExecutionRepository(s).add_pending(
            appr.id, item["action_type"], "x", item["key"], appr.payload_hash
        )
        s.commit()
    assert su.ex.check_status(item) == {"result": "absent"}
    assert su.ex.execute_action(item)["result"] == "applied"
    assert su.target.receipts(item["key"]) == 1
    execs = [e for e in su.rows(ExecutionRow, ref) if e.idempotency_key == item["key"]]
    assert [e.status for e in execs] == ["applied"]  # the same row, not a second one


def test_check_status_reports_a_payload_that_differs_and_records_nothing(su):
    ref = su.case()
    item = items_of(su, ref)[0]
    su.target.execute(item["action_type"], {"something": "else"}, item["key"])
    out = su.ex.check_status(item)
    assert out["result"] == "mismatch"
    assert su.rows(ExecutionRow, ref) == []
    assert [r.status for r in su.rows(OutboxRow, ref) if r.id == item["outbox_id"]] == ["pending"]


def test_execute_action_does_not_resend_over_a_different_payload(su):
    ref = su.case()
    item = items_of(su, ref)[0]
    su.target.execute(item["action_type"], {"something": "else"}, item["key"])
    assert su.ex.execute_action(item)["result"] == "mismatch"
    assert su.target.receipts(item["key"]) == 1


def test_a_revoked_approval_is_refused_by_the_guard_and_nothing_is_sent(su):
    ref = su.case()
    item = items_of(su, ref)[0]
    with Session(su.engine) as s:
        ApprovalRepository(s).revoke(item["approval_id"], "tester")
        s.commit()
    out = su.ex.execute_action(item)
    assert out["result"] == "refused" and "(revoked)" in out["reason"]
    assert su.target.receipts(item["key"]) == 0
    assert su.audit(ref, "write_refused")[-1]["reason"] == "revoked"


def test_an_action_type_without_a_tool_is_refused_with_no_tool(su, monkeypatch):
    from freight_exceptions import case_execute as CE

    ref = su.case()
    item = items_of(su, ref)[0]
    monkeypatch.setattr(CE, "ACTION_TOOL", {})
    out = su.ex.execute_action(item)
    assert out["result"] == "refused" and out["reason"].startswith("no_tool")
    assert su.target.receipts(item["key"]) == 0
    assert su.audit(ref, "write_refused")[-1]["reason"] == "no_tool"


def test_a_tool_failure_after_the_guard_raises_so_the_workflow_asks_the_target(su):
    ref = su.case()
    item = items_of(su, ref)[0]

    class Broken(DurableTarget):
        def execute(self, *a):
            raise RuntimeError("connection reset")

    ex = ExecuteActivities(su.engine, Broken(lambda: su.engine))
    with pytest.raises(RuntimeError, match="broker tool failed"):
        ex.execute_action(item)


# ------------------------------------------------------------ give_up


def test_give_up_resolves_the_pending_rows(su):
    ref = su.case()
    item = items_of(su, ref)[0]
    with Session(su.engine) as s:
        appr = s.get(ApprovalRow, item["approval_id"])
        from freight_exceptions.repositories import ExecutionRepository

        ExecutionRepository(s).add_pending(
            appr.id, item["action_type"], "x", item["key"], appr.payload_hash
        )
        s.commit()
    assert su.ex.give_up(item, "unknown", "no answer")["status"] == "unknown"
    (ex,) = su.rows(ExecutionRow, ref)
    assert ex.status == "unknown" and ex.result == {"reason": "no answer"}
    assert {r.status for r in su.rows(OutboxRow, ref) if r.id == item["outbox_id"]} == {"unknown"}
    assert su.audit(ref, "execution_given_up")[0]["status"] == "unknown"


def test_give_up_never_overrides_a_done_action(su):
    ref = su.case()
    item = items_of(su, ref)[0]
    su.ex.execute_action(item)
    assert su.ex.give_up(item, "failed", "late")["status"] == "done"
    (ex,) = su.rows(ExecutionRow, ref)
    assert ex.status == "applied"


def test_give_up_rejects_other_statuses(su):
    ref = su.case()
    with pytest.raises(ValueError):
        su.ex.give_up(items_of(su, ref)[0], "pending", "x")


# ------------------------------------------------------------ verify


def run_all(su, ref):
    for item in items_of(su, ref):
        assert su.ex.execute_action(item)["result"] == "applied"


def test_verify_resolves_when_every_stored_payload_matches(su):
    ref = su.case()
    run_all(su, ref)
    assert su.ex.verify(ref) == {"outcome": "resolved", "failed": []}
    assert su.state(ref) == "RESOLVED"
    assert [e["to"] for e in su.audit(ref, "state_change")][-3:] == [
        "EXECUTING",
        "VERIFYING",
        "RESOLVED",
    ]
    assert su.ex.verify(ref)["outcome"] == "resolved"  # repeating it is harmless


def test_verify_reads_the_durable_target_not_process_memory(su):
    ref = su.case()
    run_all(su, ref)
    fresh = ExecuteActivities(su.engine, DurableTarget(lambda: sa.create_engine(su.engine.url)))
    assert fresh.verify(ref)["outcome"] == "resolved"


def test_verify_fails_when_the_stored_payload_hash_differs(su):
    ref = su.case()
    run_all(su, ref)
    key = su.rows(OutboxRow, ref)[0].idempotency_key
    with Session(su.engine) as s:
        s.execute(
            sa.text(
                "update target_writes set payload = payload || '{\"edited\": 1}'::jsonb "
                "where idempotency_key = :k"
            ),
            {"k": key},
        )
        s.commit()
    out = su.ex.verify(ref)
    assert out == {"outcome": "mismatch", "failed": [key]}  # the key exists, the payload differs
    assert su.state(ref) == "INVESTIGATING"


def test_verify_fails_when_the_target_lost_a_key(su):
    ref = su.case()
    run_all(su, ref)
    key = su.rows(OutboxRow, ref)[1].idempotency_key
    with Session(su.engine) as s:
        s.execute(sa.text("delete from target_writes where idempotency_key = :k"), {"k": key})
        s.commit()
    assert su.ex.verify(ref) == {"outcome": "mismatch", "failed": [key]}
    assert su.state(ref) == "INVESTIGATING"


def test_verify_fails_if_an_outbox_row_is_not_done(su):
    ref = su.case()
    items = items_of(su, ref)
    for item in items[:3]:
        su.ex.execute_action(item)
    out = su.ex.verify(ref)
    assert out["outcome"] == "mismatch" and out["failed"] == [items[3]["key"]]


def test_verify_fails_for_a_row_not_yet_confirmed_even_if_the_target_holds_the_write(su):
    ref = su.case()
    items = items_of(su, ref)
    for item in items[:3]:
        su.ex.execute_action(item)
    with Session(su.engine) as s:
        prop = ProposalRepository(s).latest(CaseRepository(s).get(ref).id)
        payload = prop.actions[items[3]["action_index"]]["payload"]
    su.target.execute(items[3]["action_type"], payload, items[3]["key"])  # nobody recorded it
    out = su.ex.verify(ref)
    assert out == {"outcome": "mismatch", "failed": [items[3]["key"]]}
