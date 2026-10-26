"""M15.2: the four action tools of the broker MCP server (ADR-038). Each is named after a propose
action type and its argument is exactly the approved payload (strict schema, extra keys
refused). Same gate as M13.2: nothing is sent unless the approval row and its hash match.
The M13.2 tools and their tests are untouched."""

import asyncio
from datetime import datetime, timezone

import pytest
import sqlalchemy as sa
from mcp import Client

from freight_exceptions import mcp_schemas as S
from freight_exceptions.audit import canonical, sha256
from freight_exceptions.mcp_writes import ACTION_TOOL, approval_token, broker_server
from freight_exceptions.models import Proposal, ProposedAction
from freight_exceptions.orm import AuditEventRow, ExecutionRow
from freight_exceptions.repositories import ApprovalRepository, CaseRepository, ProposalRepository
from freight_exceptions.workflow import MockToolServer

NOW = datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc)

PAYLOADS = {  # the golden proposal payloads of scenario_zxou8849202
    "update_erp_status": {
        "container_no": "ZXOU8849202",
        "status": "HOLD_UNDER_RESOLUTION",
        "free_time_ended": "2026-10-02",
    },
    "correct_entry_classification": {
        "entry_no": "ABC-1234567-8",
        "line": 1,
        "from_hts": "8471.30.0100",
        "to_hts": "8471.50.0150",
        "mechanism": "amend before summary filing; PSC if already filed",
    },
    "request_bl_correction": {
        "bl_number": "HBL-SGN-55120",
        "field": "gross_weight_kg",
        "current": "1480",
        "requested": "1840",
    },
    "send_dd_dispute": {
        "invoice_id": "DD-INV-77810",
        "defects": ["Missing required content: statement", "Invoice applies 3 free days"],
        "dispute_by": "2026-11-06",
    },
}
SPEC = {  # tool -> (risk, system, required role)
    "update_erp_status": ("write", "erp", "coordinator"),
    "correct_entry_classification": ("regulated_write", "customs", "licensed_broker"),
    "request_bl_correction": ("write", "carrier", "coordinator"),
    "send_dd_dispute": ("write", "carrier", "finance"),
}
TOOLS = sorted(SPEC)
LEGACY = {"update_shipment_status", "book_appointment", "submit_psc"}


def call(server, tool, args):
    async def run():
        async with Client(server) as client:
            return await client.call_tool(tool, args)

    return asyncio.run(run())


def text(result) -> str:
    return result.content[0].text


@pytest.fixture
def target():
    return MockToolServer()


@pytest.fixture
def broker(session, target):
    return broker_server(session, target, clock=lambda: NOW, action_tools=True)


@pytest.fixture
def case(session):
    return CaseRepository(session).add("C-M152", "awaiting_approval", "ZXOU8849202")


def approve(session, case, tool, role=None, decision="approve", stored=None):
    risk, _, required = SPEC[tool]
    action = ProposedAction(tool, "x", stored or PAYLOADS[tool], risk, required, "test")
    prop = ProposalRepository(session).add(
        case.id, Proposal(case.case_ref, [], [], [], {}, [action])
    )
    role = role or required
    return ApprovalRepository(session).add(
        prop.id,
        0,
        approver="Example Approver",
        role=role,
        decision=decision,
        payload_hash=prop.actions[0]["payload_hash"],
        licence_id="LB-0001" if role == "licensed_broker" else None,
    )


def args(case, tool, approval=None, key="k-1", payload=None):
    a = {"case_ref": case.case_ref, "payload": payload or PAYLOADS[tool], "idem_key": key}
    if approval is not None:
        a["approval_token"] = approval_token(approval)
    return a


def audit(session, case, event):
    return list(
        session.scalars(
            sa.select(AuditEventRow).where(
                AuditEventRow.case_id == case.id, AuditEventRow.event == event
            )
        )
    )


def nothing_written(session, target):
    assert target.calls == []
    assert session.scalar(sa.select(sa.func.count()).select_from(ExecutionRow)) == 0


# ------------------------------------------------------------ the server and the map


def test_action_tools_are_off_by_default(session, target):
    async def names(server):
        async with Client(server) as c:
            return {t.name for t in (await c.list_tools()).tools}

    assert asyncio.run(names(broker_server(session, target))) == LEGACY


def test_action_tools_are_labelled(broker):
    async def tools():
        async with Client(broker) as c:
            return {t.name: t for t in (await c.list_tools()).tools}

    got = asyncio.run(tools())
    assert set(got) == LEGACY | set(TOOLS)
    for name, (risk, system, _) in SPEC.items():
        t = got[name]
        assert t.meta == {"risk": risk, "system": system}
        assert t.annotations.read_only_hint is False and t.annotations.idempotent_hint is True
        assert t.output_schema is not None
        assert set(t.input_schema["required"]) >= {"case_ref", "payload", "idem_key"}


def test_action_tool_map_is_the_identity_over_the_four_action_types():
    assert ACTION_TOOL == {name: name for name in TOOLS}


# ------------------------------------------------------------ strict arguments


@pytest.mark.parametrize("tool", TOOLS)
def test_payload_with_an_extra_key_is_refused_and_nothing_is_written(
    session, case, broker, target, tool
):
    approval = approve(session, case, tool)
    result = call(
        broker, tool, args(case, tool, approval, payload={**PAYLOADS[tool], "extra": "x"})
    )
    assert result.is_error
    nothing_written(session, target)


@pytest.mark.parametrize("tool", TOOLS)
def test_payload_with_a_missing_key_is_refused_and_nothing_is_written(
    session, case, broker, target, tool
):
    approval = approve(session, case, tool)
    short = dict(PAYLOADS[tool])
    short.pop(sorted(short)[0])
    result = call(broker, tool, args(case, tool, approval, payload=short))
    assert result.is_error
    nothing_written(session, target)


def test_wrong_type_is_refused(session, case, broker, target):
    approval = approve(session, case, "correct_entry_classification")
    bad = {**PAYLOADS["correct_entry_classification"], "line": "1"}
    assert call(
        broker,
        "correct_entry_classification",
        args(case, "correct_entry_classification", approval, payload=bad),
    ).is_error
    nothing_written(session, target)


def test_schemas_are_strict_models():
    for model in (
        S.UpdateErpStatus,
        S.CorrectEntryClassification,
        S.RequestBlCorrection,
        S.SendDdDispute,
    ):
        assert model.model_config["extra"] == "forbid"


# ------------------------------------------------------------ the gate (same reasons as M13.2)


@pytest.mark.parametrize("tool", TOOLS)
def test_without_token_is_refused(session, case, broker, target, tool):
    result = call(broker, tool, args(case, tool))
    assert result.is_error and "(no_token)" in text(result)
    nothing_written(session, target)
    assert audit(session, case, "write_refused")[-1].data["reason"] == "no_token"


@pytest.mark.parametrize("tool", TOOLS)
def test_changed_payload_is_a_payload_mismatch(session, case, broker, target, tool):
    approval = approve(session, case, tool)
    key = sorted(PAYLOADS[tool])[0]
    value = PAYLOADS[tool][key]
    changed = {**PAYLOADS[tool], key: [*value, "x"] if isinstance(value, list) else f"{value}x"}
    if tool == "correct_entry_classification" and key == "entry_no":
        changed = {**PAYLOADS[tool], "line": 2}
    result = call(broker, tool, args(case, tool, approval, payload=changed))
    assert result.is_error and "(payload_mismatch)" in text(result)
    nothing_written(session, target)


@pytest.mark.parametrize("tool", TOOLS)
def test_token_for_another_action_type_is_wrong_tool(session, case, broker, target, tool):
    other = next(t for t in TOOLS if t != tool)
    approval = approve(session, case, other)
    result = call(broker, tool, args(case, tool, approval))
    assert result.is_error and "(wrong_tool)" in text(result)
    nothing_written(session, target)


def test_rejected_and_revoked_are_refused(session, case, broker, target):
    rejected = approve(session, case, "update_erp_status", decision="reject")
    assert "(rejected)" in text(
        call(broker, "update_erp_status", args(case, "update_erp_status", rejected))
    )
    approval = approve(session, case, "send_dd_dispute")
    ApprovalRepository(session).revoke(approval.id, "Example Approver", clock=lambda: NOW)
    assert "(revoked)" in text(
        call(broker, "send_dd_dispute", args(case, "send_dd_dispute", approval))
    )
    nothing_written(session, target)


def test_stored_payload_edited_after_approval_is_a_hash_mismatch(session, case, broker, target):
    approval = approve(session, case, "request_bl_correction")
    row = session.get(
        __import__("freight_exceptions.orm", fromlist=["ProposalRow"]).ProposalRow,
        approval.proposal_id,
    )
    acts = [dict(row.actions[0])]
    acts[0]["payload"] = {**acts[0]["payload"], "requested": "9999"}
    row.actions = acts
    session.flush()
    result = call(broker, "request_bl_correction", args(case, "request_bl_correction", approval))
    assert result.is_error and "(hash_mismatch)" in text(result)
    nothing_written(session, target)


def test_wrong_role_for_each_tool(session, case, broker, target):
    for tool, role in (("update_erp_status", "finance"), ("send_dd_dispute", "coordinator")):
        approval = approve(session, case, tool, role=role)
        result = call(broker, tool, args(case, tool, approval, key=f"k-{tool}"))
        assert result.is_error and "(wrong_role)" in text(result)
    nothing_written(session, target)


def test_customs_action_needs_a_licensed_broker(session, case, broker, target):
    tool = "correct_entry_classification"
    # the stored action says coordinator would do; a regulated write still needs the broker
    action = ProposedAction(tool, "x", PAYLOADS[tool], "regulated_write", "coordinator", "t")
    prop = ProposalRepository(session).add(
        case.id, Proposal(case.case_ref, [], [], [], {}, [action])
    )
    approval = ApprovalRepository(session).add(
        prop.id,
        0,
        approver="Example Approver",
        role="coordinator",
        decision="approve",
        payload_hash=prop.actions[0]["payload_hash"],
        licence_id="LB-0001",
    )
    result = call(broker, tool, args(case, tool, approval))
    assert result.is_error and "(wrong_role)" in text(result)
    nothing_written(session, target)


# ------------------------------------------------------------ success


@pytest.mark.parametrize("tool", TOOLS)
def test_approved_action_is_applied_with_the_approved_payload(session, case, broker, target, tool):
    approval = approve(session, case, tool)
    out = S.WriteOut.model_validate(
        call(broker, tool, args(case, tool, approval)).structured_content
    )
    assert out.status == "applied" and out.replayed is False and out.tool == tool
    assert target.applied["k-1"]["payload"] == PAYLOADS[tool]
    assert sha256(canonical(target.applied["k-1"]["payload"])) == approval.payload_hash
    again = S.WriteOut.model_validate(
        call(broker, tool, args(case, tool, approval)).structured_content
    )
    assert again.replayed is True and again.ref == out.ref
    assert len(target.applied) == 1 and target.calls == [(tool, "k-1")]


# ------------------------------------------------------------ a pending row and the status check


def pending_row(session, approval, tool):
    from freight_exceptions.repositories import ExecutionRepository

    ex = ExecutionRepository(session).add_pending(
        approval.id, tool, "x", "k-1", approval.payload_hash
    )
    session.flush()
    return ex


@pytest.mark.parametrize("tool", TOOLS)
def test_pending_row_and_target_knows_the_key_is_replayed_without_a_send(
    session, case, broker, target, tool
):
    approval = approve(session, case, tool)
    pending_row(session, approval, tool)
    target.applied["k-1"] = {"action_type": tool, "payload": PAYLOADS[tool], "ref": "R-1"}
    out = S.WriteOut.model_validate(
        call(broker, tool, args(case, tool, approval)).structured_content
    )
    assert out.replayed and out.ref == "R-1" and target.calls == []


@pytest.mark.parametrize("tool", TOOLS)
def test_pending_row_and_target_unaware_sends_again_with_the_same_key_and_row(
    session, case, broker, target, tool
):
    approval = approve(session, case, tool)
    ex = pending_row(session, approval, tool)
    out = S.WriteOut.model_validate(
        call(broker, tool, args(case, tool, approval)).structured_content
    )
    assert out.status == "applied" and out.replayed is False
    assert target.calls == [(tool, "k-1")]  # exactly one send, status asked first
    rows = list(session.scalars(sa.select(ExecutionRow)))
    assert [r.id for r in rows] == [ex.id] and rows[0].status == "applied"
    assert audit(session, case, "resend_after_status_check")[0].data == {"key": "k-1"}


def test_the_m132_tools_still_refuse_instead_of_resending(session, case, broker, target):
    # the pinned M13.2 behaviour (ADR-033): a pending row the target does not know is refused
    from freight_exceptions.mcp_writes import approval_token as token
    from freight_exceptions.repositories import ExecutionRepository

    action = ProposedAction(
        "update_shipment_status", "erp", {"id": "S", "status": "X"}, "write", "coordinator", "t"
    )
    prop = ProposalRepository(session).add(
        case.id, Proposal(case.case_ref, [], [], [], {}, [action])
    )
    approval = ApprovalRepository(session).add(
        prop.id,
        0,
        approver="a",
        role="coordinator",
        decision="approve",
        payload_hash=prop.actions[0]["payload_hash"],
    )
    ExecutionRepository(session).add_pending(
        approval.id, "update_shipment_status", "erp", "k-1", approval.payload_hash
    )
    session.flush()
    result = call(
        broker,
        "update_shipment_status",
        {
            "case_ref": case.case_ref,
            "id": "S",
            "status": "X",
            "idem_key": "k-1",
            "approval_token": token(approval),
        },
    )
    assert result.is_error and "(execution_pending)" in text(result)
    assert target.calls == []
