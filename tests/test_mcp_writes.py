"""M13.2: the broker MCP write tools. Writes need an approval token bound to an approval row and
its payload hash; every refusal is audited and writes nothing. In-process client, mock target,
no network and no model."""

import asyncio
import logging
from datetime import datetime, timezone

import pytest
import sqlalchemy as sa
from mcp import Client

from freight_exceptions import mcp_schemas as S
from freight_exceptions.audit import canonical, sha256
from freight_exceptions.mcp_writes import approval_token, broker_server
from freight_exceptions.models import Proposal, ProposedAction
from freight_exceptions.orm import ApprovalRow, AuditEventRow, ExecutionRow, ProposalRow
from freight_exceptions.repositories import (
    ApprovalRepository,
    CaseRepository,
    ExecutionRepository,
    ProposalRepository,
)
from freight_exceptions.workflow import ApprovalError, MockToolServer

WRITE_TOOLS = {"update_shipment_status", "book_appointment", "submit_psc"}
STATUS = {"id": "SHP-ZX-0001", "status": "HOLD_UNDER_RESOLUTION"}
APPT = {"terminal": "TRM-EX-1", "container": "ZXOU1234567", "slot": "2026-10-30T09:00"}
PSC = {"entry_no": "ZX1-0000001-0", "from_hts": "8471.30.0100", "to_hts": "8471.50.0150"}
NOW = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)

ARGS = {
    "update_shipment_status": STATUS,
    "book_appointment": APPT,
    "submit_psc": {"entry_no": PSC["entry_no"]},
}
SPEC = {  # tool -> (risk, target system, stored payload, required role)
    "update_shipment_status": ("write", "erp", STATUS, "coordinator"),
    "book_appointment": ("write", "terminal", APPT, "coordinator"),
    "submit_psc": ("regulated_write", "broker_system", PSC, "licensed_broker"),
}


def call(server, tool, args):
    async def run():
        async with Client(server) as client:
            return await client.call_tool(tool, args)

    return asyncio.run(run())


def text(result) -> str:
    return result.content[0].text


def make_case(session, ref):
    return CaseRepository(session).add(ref, "awaiting_approval", "ZXOU1234567")


def make_approval(
    session,
    case,
    tool,
    role=None,
    decision="approve",
    licence="LB-0001",
    payload=None,
    required=None,
):
    risk, system, stored, spec_required = SPEC[tool]
    required = required or spec_required
    action = ProposedAction(tool, system, payload or stored, risk, required, "test")
    prop = ProposalRepository(session).add(
        case.id, Proposal(case.case_ref, [], [], [], {}, [action])
    )
    stored_hash = prop.actions[0]["payload_hash"]
    return ApprovalRepository(session).add(
        prop.id,
        0,
        approver="Example Approver",
        role=role or required,
        decision=decision,
        payload_hash=stored_hash,
        licence_id=licence if (role or required) == "licensed_broker" else None,
    )


@pytest.fixture
def target():
    return MockToolServer()


@pytest.fixture
def broker(session, target):
    return broker_server(session, target, clock=lambda: NOW)


@pytest.fixture
def case(session):
    return make_case(session, "C-M132")


def write_args(case, tool, approval=None, key="k-1", **over):
    args = {"case_ref": case.case_ref, **ARGS[tool], "idem_key": key}
    if tool == "submit_psc":
        args["payload_hash"] = approval.payload_hash if approval else "0" * 64
    if approval is not None:
        args["approval_token"] = approval_token(approval)
    return {**args, **over}


def audit_events(session, case, event):
    return list(
        session.scalars(
            sa.select(AuditEventRow).where(
                AuditEventRow.case_id == case.id, AuditEventRow.event == event
            )
        )
    )


def count(session, model):
    return session.scalar(sa.select(sa.func.count()).select_from(model))


def assert_nothing_written(session, target, executions_before):
    assert target.calls == []
    assert count(session, ExecutionRow) == executions_before


# ------------------------------------------------------------ tool list and labels


def list_tools(server):
    async def run():
        async with Client(server) as client:
            return (await client.list_tools()).tools

    return asyncio.run(run())


def test_write_tools_are_labelled_by_risk(broker):
    tools = {t.name: t for t in list_tools(broker)}
    assert set(tools) == WRITE_TOOLS
    assert tools["update_shipment_status"].meta["risk"] == "write"
    assert tools["book_appointment"].meta["risk"] == "write"
    assert tools["submit_psc"].meta["risk"] == "regulated_write"
    for t in tools.values():
        assert t.annotations.read_only_hint is False
        assert t.annotations.idempotent_hint is True
        assert t.output_schema is not None
        props = t.input_schema["properties"]
        assert "idem_key" in props and "approval_token" in props and "case_ref" in props


def test_read_servers_keep_only_read_tools():
    from pathlib import Path

    from freight_exceptions.mcp_servers import terminal_server, tms_server

    fix = Path(__file__).resolve().parent / "fixtures" / "m13_mcp"
    for server in (tms_server(fix), terminal_server(fix)):
        for t in list_tools(server):
            assert t.meta["risk"] == "read" and t.name not in WRITE_TOOLS


# ------------------------------------------------------------ the gate


@pytest.mark.parametrize("tool", sorted(WRITE_TOOLS))
def test_write_without_token_is_refused(session, case, broker, target, tool):
    before = count(session, ExecutionRow)
    result = call(broker, tool, write_args(case, tool))
    assert result.is_error
    assert "no_token" in text(result)
    assert_nothing_written(session, target, before)
    (event,) = audit_events(session, case, "write_refused")
    assert event.data == {"tool": tool, "reason": "no_token", "key": "k-1"}


def test_write_with_empty_token_is_refused(session, case, broker, target):
    result = call(
        broker,
        "update_shipment_status",
        write_args(case, "update_shipment_status", approval_token=""),
    )
    assert result.is_error and "no_token" in text(result)
    assert target.calls == []


# ------------------------------------------------------------ each refusal case


def refused(session, case, broker, target, tool, reason, **over):
    approval = over.pop("approval")
    before = count(session, ExecutionRow)
    result = call(broker, tool, write_args(case, tool, approval, **over))
    assert result.is_error, text(result)
    assert f"({reason})" in text(result)
    assert_nothing_written(session, target, before)
    events = audit_events(session, case, "write_refused")
    assert events[-1].data["reason"] == reason
    return result


@pytest.mark.parametrize("token", ["apr-1", "garbage", "apr-1-" + "z" * 64, "apr-x-" + "0" * 64])
def test_malformed_token(session, case, broker, target, token):
    refused(
        session,
        case,
        broker,
        target,
        "update_shipment_status",
        "bad_token",
        approval=make_approval(session, case, "update_shipment_status"),
        approval_token=token,
    )


def test_unknown_approval(session, case, broker, target):
    refused(
        session,
        case,
        broker,
        target,
        "update_shipment_status",
        "unknown_approval",
        approval=make_approval(session, case, "update_shipment_status"),
        approval_token="apr-99999999-" + "0" * 64,
    )


def test_token_of_another_case(session, case, broker, target):
    other = make_case(session, "C-OTHER")
    approval = make_approval(session, other, "update_shipment_status")
    refused(
        session, case, broker, target, "update_shipment_status", "other_case", approval=approval
    )


def test_token_for_another_tool(session, case, broker, target):
    approval = make_approval(session, case, "book_appointment")
    refused(
        session,
        case,
        broker,
        target,
        "update_shipment_status",
        "wrong_tool",
        approval=approval,
    )


def test_rejected_approval(session, case, broker, target):
    approval = make_approval(session, case, "update_shipment_status", decision="reject")
    refused(session, case, broker, target, "update_shipment_status", "rejected", approval=approval)


def test_revoked_approval(session, case, broker, target):
    approval = make_approval(session, case, "update_shipment_status")
    ApprovalRepository(session).revoke(approval.id, "Example Approver", clock=lambda: NOW)
    refused(session, case, broker, target, "update_shipment_status", "revoked", approval=approval)
    assert len(audit_events(session, case, "approval_revoked")) == 1


def test_token_with_another_hash(session, case, broker, target):
    approval = make_approval(session, case, "update_shipment_status")
    refused(
        session,
        case,
        broker,
        target,
        "update_shipment_status",
        "hash_mismatch",
        approval=approval,
        approval_token=f"apr-{approval.id}-{'0' * 64}",
    )


def test_stored_payload_edited_after_approval(session, case, broker, target):
    approval = make_approval(session, case, "update_shipment_status")
    row = session.get(ProposalRow, approval.proposal_id)
    actions = [dict(row.actions[0])]
    actions[0]["payload"] = {**actions[0]["payload"], "status": "RELEASED"}
    row.actions = actions
    session.flush()
    refused(
        session, case, broker, target, "update_shipment_status", "hash_mismatch", approval=approval
    )


@pytest.mark.parametrize(
    "tool,over",
    [
        ("update_shipment_status", {"status": "RELEASED"}),
        ("update_shipment_status", {"id": "SHP-OTHER"}),
        ("book_appointment", {"slot": "2026-10-31T09:00"}),
        ("book_appointment", {"container": "ZXOU7654321"}),
        ("submit_psc", {"payload_hash": "1" * 64}),
        ("submit_psc", {"entry_no": "ZX1-9999999-9"}),
    ],
)
def test_token_for_a_different_payload(session, case, broker, target, tool, over):
    approval = make_approval(session, case, tool)
    refused(session, case, broker, target, tool, "payload_mismatch", approval=approval, **over)


def test_regulated_write_needs_licensed_broker_role(session, case, broker, target):
    approval = make_approval(session, case, "submit_psc", role="coordinator")
    refused(session, case, broker, target, "submit_psc", "wrong_role", approval=approval)


def test_regulated_write_ignores_a_weaker_stored_required_role(session, case, broker, target):
    approval = make_approval(
        session, case, "submit_psc", role="coordinator", required="coordinator"
    )
    approval.licence_id = "LB-0001"  # a licence id alone does not make a coordinator a broker
    session.flush()
    refused(session, case, broker, target, "submit_psc", "wrong_role", approval=approval)


def test_refusal_is_committed_so_the_audit_row_is_durable(session, case, broker, monkeypatch):
    commits = []
    real = session.commit
    monkeypatch.setattr(session, "commit", lambda: (commits.append(1), real())[1])
    call(broker, "update_shipment_status", write_args(case, "update_shipment_status"))
    assert commits


def test_regulated_write_needs_licence_id(session, case, broker, target):
    approval = make_approval(session, case, "submit_psc", licence=None)
    approval.licence_id = None
    session.flush()
    refused(session, case, broker, target, "submit_psc", "wrong_role", approval=approval)


def test_write_by_wrong_role(session, case, broker, target):
    approval = make_approval(session, case, "update_shipment_status", role="finance")
    refused(
        session, case, broker, target, "update_shipment_status", "wrong_role", approval=approval
    )


def test_idem_key_used_for_another_approval(session, case, broker, target):
    first = make_approval(session, case, "update_shipment_status")
    assert not call(
        broker, "update_shipment_status", write_args(case, "update_shipment_status", first)
    ).is_error
    second = make_approval(session, case, "book_appointment")
    before_calls = list(target.calls)
    result = call(broker, "book_appointment", write_args(case, "book_appointment", second))
    assert result.is_error and "(idem_key_reused)" in text(result)
    assert target.calls == before_calls


def test_used_token_with_another_idem_key(session, case, broker, target):
    approval = make_approval(session, case, "update_shipment_status")
    assert not call(
        broker, "update_shipment_status", write_args(case, "update_shipment_status", approval)
    ).is_error
    before_calls = list(target.calls)
    result = call(
        broker,
        "update_shipment_status",
        write_args(case, "update_shipment_status", approval, key="k-2"),
    )
    assert result.is_error and "(token_used)" in text(result)
    assert target.calls == before_calls
    assert len(target.applied) == 1


def test_unknown_case_logs_a_warning_and_writes_nothing(session, broker, target, caplog):
    audit_before = count(session, AuditEventRow)
    before = count(session, ExecutionRow)
    with caplog.at_level(logging.WARNING, logger="freight_exceptions.mcp_writes"):
        result = call(
            broker,
            "update_shipment_status",
            {
                **STATUS,
                "case_ref": "NO-SUCH-CASE",
                "idem_key": "k-1",
                "approval_token": "apr-1-" + "0" * 64,
            },
        )
    assert result.is_error and "(unknown_case)" in text(result)
    assert any(
        r.levelno == logging.WARNING and "NO-SUCH-CASE" in r.getMessage() for r in caplog.records
    )
    assert count(session, AuditEventRow) == audit_before
    assert_nothing_written(session, target, before)


# ------------------------------------------------------------ success and idempotency


@pytest.mark.parametrize("tool", sorted(WRITE_TOOLS))
def test_approved_write_is_applied_and_retry_is_idempotent(session, case, broker, target, tool):
    approval = make_approval(session, case, tool)
    args = write_args(case, tool, approval)
    first = S.WriteOut.model_validate(call(broker, tool, args).structured_content)
    assert first.status == "applied" and first.replayed is False
    assert first.ref.startswith(tool.upper())
    assert len(target.applied) == 1

    again = S.WriteOut.model_validate(call(broker, tool, args).structured_content)
    assert again.replayed is True and again.ref == first.ref and again.status == "applied"
    assert len(target.applied) == 1
    assert target.calls == [(tool, "k-1")]
    (row,) = session.scalars(sa.select(ExecutionRow).where(ExecutionRow.approval_id == approval.id))
    assert row.status == "applied" and row.idempotency_key == "k-1"
    assert row.payload_hash == approval.payload_hash and row.action_type == tool
    assert len(audit_events(session, case, "executed")) == 1
    assert audit_events(session, case, "write_refused") == []


def test_target_receives_the_approved_payload(session, case, broker, target):
    approval = make_approval(session, case, "submit_psc")
    call(broker, "submit_psc", write_args(case, "submit_psc", approval))
    assert target.applied["k-1"]["payload"] == PSC
    assert sha256(canonical(target.applied["k-1"]["payload"])) == approval.payload_hash


def test_timeout_after_apply_checks_status_and_does_not_write_twice(session, case):
    target = MockToolServer(timeout_after_apply={"update_shipment_status"})
    broker = broker_server(session, target, clock=lambda: NOW)
    approval = make_approval(session, case, "update_shipment_status")
    out = S.WriteOut.model_validate(
        call(
            broker, "update_shipment_status", write_args(case, "update_shipment_status", approval)
        ).structured_content
    )
    assert out.status == "applied_confirmed_after_timeout"
    assert len(target.applied) == 1 and len(target.calls) == 1
    assert len(audit_events(session, case, "timeout")) == 1


def test_pending_execution_is_resolved_by_status_check_not_a_second_write(
    session, case, broker, target
):
    approval = make_approval(session, case, "update_shipment_status")
    ExecutionRepository(session).add_pending(
        approval.id, "update_shipment_status", "erp", "k-1", approval.payload_hash
    )
    session.flush()
    result = call(
        broker, "update_shipment_status", write_args(case, "update_shipment_status", approval)
    )
    assert result.is_error and "(execution_pending)" in text(result)
    assert target.calls == []
    target.applied["k-1"] = {"ref": "ERP-0001"}  # the earlier write did reach the target
    out = S.WriteOut.model_validate(
        call(
            broker, "update_shipment_status", write_args(case, "update_shipment_status", approval)
        ).structured_content
    )
    assert out.replayed and out.ref == "ERP-0001"
    assert target.calls == []


# ------------------------------------------------------------ revoke()


def test_revoke_sets_revoked_at_and_audits(session, case):
    approval = make_approval(session, case, "update_shipment_status")
    row = ApprovalRepository(session).revoke(approval.id, "Example Approver", clock=lambda: NOW)
    assert row.revoked_at == NOW
    (event,) = audit_events(session, case, "approval_revoked")
    assert event.data == {"approval_id": approval.id} and event.actor == "Example Approver"


def test_revoke_refuses_an_executed_approval(session, case, broker):
    approval = make_approval(session, case, "update_shipment_status")
    call(broker, "update_shipment_status", write_args(case, "update_shipment_status", approval))
    with pytest.raises(ApprovalError, match="already executed"):
        ApprovalRepository(session).revoke(approval.id, "x")
    assert session.get(ApprovalRow, approval.id).revoked_at is None


def test_revoke_refuses_an_already_revoked_approval(session, case):
    approval = make_approval(session, case, "update_shipment_status")
    ApprovalRepository(session).revoke(approval.id, "x", clock=lambda: NOW)
    with pytest.raises(ApprovalError, match="already revoked"):
        ApprovalRepository(session).revoke(approval.id, "x")
    assert len(audit_events(session, case, "approval_revoked")) == 1


def test_revoke_refuses_a_rejected_approval(session, case):
    approval = make_approval(session, case, "update_shipment_status", decision="reject")
    with pytest.raises(ApprovalError, match="nothing to revoke"):
        ApprovalRepository(session).revoke(approval.id, "x")
    assert approval.revoked_at is None
    assert audit_events(session, case, "approval_revoked") == []


def test_revoke_refuses_an_unknown_approval(session):
    with pytest.raises(ApprovalError, match="unknown approval"):
        ApprovalRepository(session).revoke(987654, "x")
