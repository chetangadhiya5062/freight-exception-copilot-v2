"""Durable mock target and the execute activities of the case workflow (M15.2, ADR-038).

The target keeps its writes in Postgres and commits in its own session, like a separate system:
a write it accepted stays accepted whatever happens to our process or our own transaction."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import sqlalchemy as sa
from mcp import Client
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from temporalio import activity

from . import mcp_schemas as S
from .audit import canonical, sha256
from .case_decision import decide
from .mcp_writes import ACTION_TOOL, approval_token, broker_server
from .orm import ApprovalRow, CaseRow, OutboxRow, ProposalRow, TargetWriteRow
from .repositories import (
    ApprovalRepository,
    AuditRepository,
    CaseRepository,
    ExecutionRepository,
    ProposalRepository,
)
from .workflow import ALLOWED, State, idempotency_key, target_matches

# The guard's own refusal (mcp_writes.Refused), as the MCP client returns it.
REFUSED = re.compile(r"^(?:Error executing tool \w+: )?refused \(\w+\):")


class DurableTarget:
    """Same `execute` / `status` interface as `workflow.MockToolServer`, stored in `target_writes`.
    The first call with a key applies the write; later calls with that key only count a receipt."""

    def __init__(self, engine: Callable[[], Engine]):
        self._engine = engine

    def execute(self, action_type: str, payload: dict, idem_key: str) -> dict:
        ref = f"{action_type.upper()}-{idem_key[:8]}"
        ins = pg.insert(TargetWriteRow).values(
            idempotency_key=idem_key, tool=action_type, payload=payload, ref=ref, receipts=1
        )
        stmt = ins.on_conflict_do_update(
            index_elements=[TargetWriteRow.idempotency_key],
            set_={"receipts": TargetWriteRow.receipts + 1},
        ).returning(TargetWriteRow.receipts, TargetWriteRow.ref)
        with Session(self._engine()) as s:
            receipts, stored_ref = s.execute(stmt).one()
            s.commit()
        return {"status": "applied" if receipts == 1 else "already_applied", "ref": stored_ref}

    def status(self, idem_key: str) -> Optional[dict[str, Any]]:
        with Session(self._engine()) as s:
            row = s.get(TargetWriteRow, idem_key)
            if row is None:
                return None
            return {"action_type": row.tool, "payload": row.payload, "ref": row.ref}

    def receipts(self, idem_key: str) -> int:
        with Session(self._engine()) as s:
            row = s.get(TargetWriteRow, idem_key)
            return 0 if row is None else row.receipts


class ExecuteActivities:
    """The only activities that send a write (rule 4, rule 5). Plain dicts in and out.

    `begin_execute` records the intent (outbox rows) in the same transaction that moves the case
    to EXECUTING. `execute_action` is the write activity: the workflow gives it one attempt. After
    any failure the workflow calls `check_status` first and only sends again if the target does
    not know the key. `give_up` and `verify` leave no execution or outbox row pending."""

    def __init__(self, engine: Engine, target: Any, clock: Optional[Callable[[], datetime]] = None):
        self.engine = engine
        self.target = target
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    # ------------------------------------------------------------ helpers

    def _action(self, session: Session, ob: OutboxRow) -> tuple[ApprovalRow, dict]:
        appr = session.get(ApprovalRow, ob.approval_id)
        return appr, session.get(ProposalRow, appr.proposal_id).actions[appr.action_index]

    def _item(self, session: Session, ob: OutboxRow) -> dict:
        appr, action = self._action(session, ob)
        return {
            "outbox_id": ob.id,
            "approval_id": appr.id,
            "action_index": appr.action_index,
            "action_type": action["action_type"],
            "key": ob.idempotency_key,
            "payload_hash": ob.payload_hash,
            "status": ob.status,
        }

    def _move(self, session: Session, row: CaseRow, to: State, why: str) -> None:
        frm = State(row.state)
        if to not in ALLOWED[frm]:
            raise ValueError(f"{frm.value} -> {to.value} not allowed")
        AuditRepository(session, self.clock).append(
            row.id, "workflow", "state_change", {"from": frm.value, "to": to.value, "why": why}
        )
        row.state = to.value

    def _record_applied(self, session: Session, ob: OutboxRow, ref: str, how: str) -> None:
        """The target holds the write: execution applied, outbox done. Safe to repeat."""
        execs = ExecutionRepository(session)
        appr, action = self._action(session, ob)
        ex = execs.for_approval(appr.id)
        if ex is None:
            ex = execs.add_pending(
                appr.id,
                action["action_type"],
                action["target_system"],
                ob.idempotency_key,
                appr.payload_hash,
            )
        if ex.status != "applied":
            ex.status, ex.result = "applied", {"tool_status": "applied", "ref": ref}
            AuditRepository(session, self.clock).append(
                ob.case_id,
                "workflow",
                "execution_confirmed",
                {"key": ob.idempotency_key, "ref": ref, "how": how},
            )
        ob.status, ob.done_at = "done", self.clock()
        session.commit()

    def _check(self, session: Session, ob: OutboxRow) -> dict:
        found = self.target.status(ob.idempotency_key)
        if found is None:
            return {"result": "absent"}
        if sha256(canonical(found["payload"])) != ob.payload_hash:
            return {"result": "mismatch", "reason": "target holds another payload"}
        self._record_applied(session, ob, found["ref"], "status check")
        return {"result": "applied", "ref": found["ref"]}

    # ------------------------------------------------------------ activities

    @activity.defn(name="begin_execute")
    def begin_execute(self, case_ref: str) -> list[dict]:
        """One transaction: re-read the decisions, write an outbox row per approved action and
        move the case to EXECUTING. Repeating it adds nothing."""
        with Session(self.engine) as session:
            row = CaseRepository(session).get(case_ref)
            prop = ProposalRepository(session).latest(row.id)
            actions = [
                {"index": i, "payload_hash": sha256(canonical(a["payload"]))}
                for i, a in enumerate(prop.actions)
            ]
            approvals = ApprovalRepository(session).list_for_proposal(prop.id)
            verdict = decide(
                actions,
                [
                    {
                        "action_index": a.action_index,
                        "decision": a.decision,
                        "payload_hash": a.payload_hash,
                        "revoked": a.revoked_at is not None,
                    }
                    for a in approvals
                ],
            )
            if verdict["outcome"] != "approved_pending_execution":
                raise ValueError(f"cannot execute: {verdict['outcome']} ({verdict['reason']})")
            for a in sorted(approvals, key=lambda x: x.action_index):
                if a.decision != "approve":
                    continue
                action = prop.actions[a.action_index]
                session.execute(
                    pg.insert(OutboxRow)
                    .values(
                        approval_id=a.id,
                        case_id=row.id,
                        idempotency_key=idempotency_key(
                            case_ref, action["action_type"], action["payload"]
                        ),
                        payload_hash=a.payload_hash,
                        status="pending",
                    )
                    .on_conflict_do_nothing(index_elements=[OutboxRow.approval_id])
                )
            if row.state == State.AWAITING_APPROVAL.value:
                self._move(session, row, State.EXECUTING, "approved actions go to the outbox")
            session.commit()
            rows = session.scalars(
                sa.select(OutboxRow).where(OutboxRow.case_id == row.id).order_by(OutboxRow.id)
            ).all()
            return [self._item(session, ob) for ob in rows]

    @activity.defn(name="check_status")
    def check_status(self, item: dict) -> dict:
        """Ask the target whether the write is there. Sends nothing to the target."""
        with Session(self.engine) as session:
            return self._check(session, session.get(OutboxRow, item["outbox_id"]))

    @activity.defn(name="execute_action")
    def execute_action(self, item: dict) -> dict:
        """The write. Status check first (rule 5), then the guarded broker tool."""
        with Session(self.engine) as session:
            ob = session.get(OutboxRow, item["outbox_id"])
            if ob.status == "done":
                ex = ExecutionRepository(session).for_approval(ob.approval_id)
                return {"result": "applied", "ref": ex.result["ref"]}
            checked = self._check(session, ob)
            if checked["result"] != "absent":
                return checked
            appr, action = self._action(session, ob)
            tool = ACTION_TOOL.get(action["action_type"])
            case = session.get(CaseRow, ob.case_id)
            if tool is None:
                AuditRepository(session, self.clock).append(
                    case.id,
                    "workflow",
                    "write_refused",
                    {"tool": action["action_type"], "reason": "no_tool", "key": ob.idempotency_key},
                )
                session.commit()
                return {"result": "refused", "reason": f"no_tool: {action['action_type']}"}
            server = broker_server(session, self.target, self.clock, action_tools=True)
            args = {
                "case_ref": case.case_ref,
                "payload": action["payload"],
                "idem_key": ob.idempotency_key,
                "approval_token": approval_token(appr),
            }

            async def send():
                async with Client(server) as client:
                    return await client.call_tool(tool, args)

            result = asyncio.run(send())
            if result.is_error:
                message = result.content[0].text
                if REFUSED.match(message):  # the guard said no: nothing was sent
                    return {"result": "refused", "reason": message}
                # anything else may have happened after the target accepted: the workflow
                # must ask the target before it does anything (rule 5)
                raise RuntimeError(f"broker tool failed: {message}")
            out = S.WriteOut.model_validate(result.structured_content)
            ob.status, ob.done_at = "done", self.clock()
            session.commit()
            return {"result": "applied", "ref": out.ref}

    @activity.defn(name="give_up")
    def give_up(self, item: dict, status: str, reason: str) -> dict:
        """Resolve an action the workflow cannot finish: outbox and any pending execution get
        `failed` (refused, mismatch) or `unknown` (no answer from the target)."""
        if status not in ("failed", "unknown"):
            raise ValueError(f"status must be failed or unknown, got {status!r}")
        with Session(self.engine) as session:
            ob = session.get(OutboxRow, item["outbox_id"])
            if ob.status == "done":
                return {"status": "done"}
            ex = ExecutionRepository(session).for_approval(ob.approval_id)
            if ex is not None and ex.status == "pending":
                ex.status, ex.result = status, {"reason": reason}
            ob.status, ob.done_at = status, self.clock()
            AuditRepository(session, self.clock).append(
                ob.case_id,
                "workflow",
                "execution_given_up",
                {"key": ob.idempotency_key, "status": status, "reason": reason},
            )
            session.commit()
            return {"status": status}

    @activity.defn(name="verify")
    def verify(self, case_ref: str) -> dict:
        """EXECUTING -> VERIFYING; read every key from the target and compare the stored payload
        hash with the approved one; then RESOLVED, or INVESTIGATING if anything differs."""
        with Session(self.engine) as session:
            row = CaseRepository(session).get(case_ref)
            if row.state == State.RESOLVED.value:
                return {"outcome": "resolved", "failed": []}
            if row.state == State.EXECUTING.value:
                self._move(session, row, State.VERIFYING, "re-reading the target")
                session.commit()
            obs = session.scalars(sa.select(OutboxRow).where(OutboxRow.case_id == row.id)).all()
            failed = sorted(
                ob.idempotency_key
                for ob in obs
                if ob.status != "done"
                or not target_matches(self.target, ob.idempotency_key, ob.payload_hash)
            )
            if failed or not obs:
                self._move(session, row, State.INVESTIGATING, f"verification failed: {failed}")
                session.commit()
                return {"outcome": "mismatch", "failed": failed}
            self._move(session, row, State.RESOLVED, "all actions confirmed in the target")
            session.commit()
            return {"outcome": "resolved", "failed": []}

    def all(self) -> list:
        return [
            self.begin_execute,
            self.check_status,
            self.execute_action,
            self.give_up,
            self.verify,
        ]
