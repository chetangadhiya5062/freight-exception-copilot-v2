"""Mock broker MCP server with labelled write tools (M13.2, ADR-033).

Three tools from the design table: `update_shipment_status` and `book_appointment` (risk
"write") and `submit_psc` (risk "regulated_write"). Every call needs an approval token. The
token only names an approval row; the checks on that row are the safety (ADR-033). A refused
call is logged in the audit trail, writes nothing and sends nothing to the target. The target
is a `MockToolServer`: no network, no real system. Reuses the approvals and executions tables
and the payload hash code (`audit.canonical`, `audit.sha256`)."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Callable, Optional

import sqlalchemy as sa
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from sqlalchemy.orm import Session

from freight_exceptions import mcp_schemas as S

from .audit import canonical, sha256
from .orm import ApprovalRow, CaseRow, ExecutionRow, ProposalRow
from .repositories import AuditRepository, ExecutionRepository
from .workflow import ApprovalError, MockToolServer, check_approver, run_write

log = logging.getLogger(__name__)

WRITE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
TOKEN_RE = re.compile(r"^apr-([0-9]+)-([0-9a-f]{64})$")
# Propose action type -> broker tool (ADR-038). The identity map, still checked by the guard.
ACTION_TOOL = {
    name: name
    for name in (
        "update_erp_status",
        "correct_entry_classification",
        "request_bl_correction",
        "send_dd_dispute",
    )
}


def approval_token(approval: ApprovalRow) -> str:
    """A reference to an approval row, not a secret: anyone who knows the id and the payload
    hash can build it (ADR-033)."""
    return f"apr-{approval.id}-{approval.payload_hash}"


class Refused(ToolError):
    def __init__(self, reason: str, message: str):
        super().__init__(f"refused ({reason}): {message}")
        self.reason = reason


def broker_server(
    session: Session,
    target: MockToolServer,
    clock: Optional[Callable[[], datetime]] = None,
    *,
    action_tools: bool = False,
) -> MCPServer:
    """`action_tools=True` adds the four tools named after the propose action types (ADR-038)."""
    audit = AuditRepository(session, clock)
    executions = ExecutionRepository(session)

    def refuse(case: CaseRow, tool: str, idem_key: str, reason: str, message: str) -> Refused:
        audit.append(
            case.id,
            "broker_mcp",
            "write_refused",
            {"tool": tool, "reason": reason, "key": idem_key},
        )
        session.commit()
        return Refused(reason, message)

    def guarded_write(
        tool: str,
        risk: str,
        case_ref: str,
        token: Optional[str],
        idem_key: str,
        payload: dict,
        payload_hash: Optional[str] = None,
        entry_no: Optional[str] = None,
        resend_after_status_check: bool = False,
    ) -> S.WriteOut:
        case = session.scalars(sa.select(CaseRow).where(CaseRow.case_ref == case_ref)).first()
        if case is None:
            log.warning("write refused: %s on unknown case %r (nothing written)", tool, case_ref)
            raise Refused("unknown_case", f"unknown case {case_ref}")

        def no(reason: str, message: str) -> Refused:
            return refuse(case, tool, idem_key, reason, message)

        if not token:
            raise no("no_token", f"{tool} needs an approval token")
        m = TOKEN_RE.match(token)
        if m is None:
            raise no("bad_token", "approval token is malformed")
        approval_id, token_hash = int(m.group(1)), m.group(2)
        approval = session.get(ApprovalRow, approval_id)
        if approval is None:
            raise no("unknown_approval", f"no approval {approval_id}")
        prop = session.get(ProposalRow, approval.proposal_id)
        if prop.case_id != case.id:
            raise no("other_case", "approval belongs to another case")
        action = prop.actions[approval.action_index]
        expected = ACTION_TOOL.get(action["action_type"], action["action_type"])
        if expected != tool or action["risk"] != risk:
            raise no("wrong_tool", f"approval is for {action['action_type']}, not {tool}")
        if approval.decision != "approve":
            raise no("rejected", "approval was rejected")
        if approval.revoked_at is not None:
            raise no("revoked", "approval was revoked")
        if token_hash != approval.payload_hash or (
            sha256(canonical(action["payload"])) != approval.payload_hash
        ):
            raise no("hash_mismatch", "token or stored payload differs from the approved hash")
        if tool == "submit_psc":
            if (
                payload_hash != approval.payload_hash
                or action["payload"].get("entry_no") != entry_no
            ):
                raise no("payload_mismatch", "payload differs from the approved payload")
        elif sha256(canonical(payload)) != approval.payload_hash:
            raise no("payload_mismatch", "payload differs from the approved payload")
        required = "licensed_broker" if risk == "regulated_write" else action["required_role"]
        try:
            check_approver(tool, risk, required, approval.role, approval.licence_id)
        except ApprovalError as e:
            raise no("wrong_role", str(e)) from None

        prior = executions.for_approval(approval.id)
        by_key: Optional[ExecutionRow] = executions.by_key(idem_key)
        if by_key is not None and by_key.approval_id != approval.id:
            raise no("idem_key_reused", "idem_key was used for another approval")
        if prior is not None and prior.idempotency_key != idem_key:
            raise no("token_used", "approval was already executed under another idem_key")
        ex: Optional[ExecutionRow] = None
        if prior is not None:
            if prior.status != "applied":
                # Rule 5: ask the target before anything else; never write again blindly.
                found = target.status(idem_key)
                if found is None:
                    if not resend_after_status_check:
                        raise no("execution_pending", f"execution is {prior.status}")
                    # The target was asked and does not know the key: the earlier attempt never
                    # arrived. Send again with the same key and the same pending row (ADR-038).
                    audit.append(
                        case.id, "broker_mcp", "resend_after_status_check", {"key": idem_key}
                    )
                    ex = prior
                else:
                    prior.status, prior.result = (
                        "applied",
                        {"tool_status": "applied", "ref": found["ref"]},
                    )
                    session.commit()
            if ex is None:
                return S.WriteOut(
                    tool=tool,
                    status=prior.result["tool_status"],
                    ref=prior.result["ref"],
                    idem_key=idem_key,
                    approval_id=approval.id,
                    replayed=True,
                )

        if ex is None:
            ex = executions.add_pending(
                approval.id, tool, action["target_system"], idem_key, approval.payload_hash
            )
            session.commit()  # the pending row is durable before the write is sent
        result = run_write(
            target,
            tool,
            action["payload"],
            idem_key,
            lambda err: audit.append(
                case.id, "broker_mcp", "timeout", {"tool": tool, "error": err}
            ),
        )
        ex.status = "applied"
        ex.result = {"tool_status": result["status"], "ref": result["ref"]}
        audit.append(
            case.id,
            "broker_mcp",
            "executed",
            {"tool": tool, "key": idem_key, "approval_id": approval.id, **ex.result},
        )
        session.commit()
        return S.WriteOut(
            tool=tool,
            status=result["status"],
            ref=result["ref"],
            idem_key=idem_key,
            approval_id=approval.id,
            replayed=False,
        )

    server = MCPServer("example-broker")

    @server.tool(annotations=WRITE_ANNOTATIONS, meta={"risk": "write", "system": "erp"})
    def update_shipment_status(
        case_ref: str, id: str, status: str, idem_key: str, approval_token: Optional[str] = None
    ) -> S.WriteOut:
        """Set a shipment status in the ERP. Risk: write. Needs an approval token."""
        return guarded_write(
            "update_shipment_status",
            "write",
            case_ref,
            approval_token,
            idem_key,
            {"id": id, "status": status},
        )

    @server.tool(annotations=WRITE_ANNOTATIONS, meta={"risk": "write", "system": "terminal"})
    def book_appointment(
        case_ref: str,
        terminal: str,
        container: str,
        slot: str,
        idem_key: str,
        approval_token: Optional[str] = None,
    ) -> S.WriteOut:
        """Book a pickup appointment at a terminal. Risk: write. Needs an approval token."""
        return guarded_write(
            "book_appointment",
            "write",
            case_ref,
            approval_token,
            idem_key,
            {"terminal": terminal, "container": container, "slot": slot},
        )

    @server.tool(
        annotations=WRITE_ANNOTATIONS, meta={"risk": "regulated_write", "system": "broker_system"}
    )
    def submit_psc(
        case_ref: str,
        entry_no: str,
        payload_hash: str,
        idem_key: str,
        approval_token: Optional[str] = None,
    ) -> S.WriteOut:
        """Submit a post-summary correction. Risk: regulated_write. Needs an approval token
        and a licensed-broker approval."""
        return guarded_write(
            "submit_psc",
            "regulated_write",
            case_ref,
            approval_token,
            idem_key,
            {},
            payload_hash=payload_hash,
            entry_no=entry_no,
        )

    if action_tools:
        _add_action_tools(server, guarded_write)
    return server


def _add_action_tools(server: MCPServer, guarded_write: Callable[..., S.WriteOut]) -> None:
    """One strict `payload` argument per tool; it must equal the approved payload. Extra or
    missing keys fail validation before the guard runs. The system names are design choices."""

    @server.tool(annotations=WRITE_ANNOTATIONS, meta={"risk": "write", "system": "erp"})
    def update_erp_status(
        case_ref: str,
        payload: S.UpdateErpStatus,
        idem_key: str,
        approval_token: Optional[str] = None,
    ) -> S.WriteOut:
        """Set the ERP status of a container. Risk: write. Needs an approval token."""
        return guarded_write(
            "update_erp_status",
            "write",
            case_ref,
            approval_token,
            idem_key,
            payload.model_dump(),
            resend_after_status_check=True,
        )

    @server.tool(
        annotations=WRITE_ANNOTATIONS, meta={"risk": "regulated_write", "system": "customs"}
    )
    def correct_entry_classification(
        case_ref: str,
        payload: S.CorrectEntryClassification,
        idem_key: str,
        approval_token: Optional[str] = None,
    ) -> S.WriteOut:
        """Correct the tariff classification of an entry line. Risk: regulated_write. Needs an
        approval token and a licensed-broker approval."""
        return guarded_write(
            "correct_entry_classification",
            "regulated_write",
            case_ref,
            approval_token,
            idem_key,
            payload.model_dump(),
            resend_after_status_check=True,
        )

    @server.tool(annotations=WRITE_ANNOTATIONS, meta={"risk": "write", "system": "carrier"})
    def request_bl_correction(
        case_ref: str,
        payload: S.RequestBlCorrection,
        idem_key: str,
        approval_token: Optional[str] = None,
    ) -> S.WriteOut:
        """Ask the carrier to correct a bill of lading field. Risk: write. Needs an approval
        token."""
        return guarded_write(
            "request_bl_correction",
            "write",
            case_ref,
            approval_token,
            idem_key,
            payload.model_dump(),
            resend_after_status_check=True,
        )

    @server.tool(annotations=WRITE_ANNOTATIONS, meta={"risk": "write", "system": "carrier"})
    def send_dd_dispute(
        case_ref: str,
        payload: S.SendDdDispute,
        idem_key: str,
        approval_token: Optional[str] = None,
    ) -> S.WriteOut:
        """Send a detention and demurrage invoice dispute to the carrier. Risk: write. Needs an
        approval token."""
        return guarded_write(
            "send_dd_dispute",
            "write",
            case_ref,
            approval_token,
            idem_key,
            payload.model_dump(),
            resend_after_status_check=True,
        )
