"""Live case status for the UI (M16.2, ADR-041): a snapshot and a Server-Sent Events stream.

Changes are found by polling the database: every tick reads the snapshot in a fresh session and
sends it only if it differs from the last one sent. LISTEN/NOTIFY was rejected: every write path
(API, worker) would have to notify. The intervals below are design choices; no source gives them.

A stream ends when the client leaves, when the case reaches a state that has no exit in the state
machine (event `end`; derived from `workflow.ALLOWED`, never typed out), or at the lifetime. A case
that is rejected or escalated is not finished (it can return to INVESTIGATING), so the lifetime
guarantees that no stream stays open for ever; the browser then reconnects by itself."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .repositories import (
    ApprovalRepository,
    CaseRepository,
    ExecutionRepository,
    ProposalRepository,
)
from .schemas import ActionStatus, CaseStatusOut
from .workflow import ALLOWED, State

# States with no exit: the case will not change again.
FINISHED_STATES = frozenset(s for s, nxt in ALLOWED.items() if not nxt)


@dataclass(frozen=True)
class EventTiming:
    """Design choices (ADR-041)."""

    poll_s: float = 1.0
    heartbeat_s: float = 15.0
    lifetime_s: float = 300.0
    retry_ms: int = 3000


def snapshot(session: Session, case_ref: str) -> CaseStatusOut | None:
    row = CaseRepository(session).get(case_ref)
    if row is None:
        return None
    prop = ProposalRepository(session).latest(row.id)
    approvals, executions = ApprovalRepository(session), ExecutionRepository(session)
    actions = []
    for i in range(len(prop.actions) if prop else 0):
        a = approvals.get(prop.id, i)
        e = executions.for_approval(a.id) if a else None
        actions.append(
            ActionStatus(
                index=i,
                decision=a.decision if a else None,
                approver=a.approver if a else None,
                execution_status=e.status if e else None,
            )
        )
    return CaseStatusOut(
        case_ref=row.case_ref,
        state=row.state,
        finished=State(row.state) in FINISHED_STATES,
        actions=actions,
    )


def _frame(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


async def event_stream(
    engine: Engine,
    case_ref: str,
    timing: EventTiming,
    disconnected: Callable[[], Any],
) -> AsyncIterator[str]:
    def read() -> CaseStatusOut | None:
        with Session(engine) as s:
            return snapshot(s, case_ref)

    yield f"retry: {timing.retry_ms}\n\n"
    started = last_beat = time.monotonic()
    last_sent = None
    while time.monotonic() - started < timing.lifetime_s:
        if await disconnected():
            return
        current = await run_in_threadpool(read)
        if current is not None and current != last_sent:
            last_sent = current
            yield _frame("case", current.model_dump_json())
            if current.finished:
                yield _frame("end", "{}")
                return
            last_beat = time.monotonic()
        elif time.monotonic() - last_beat >= timing.heartbeat_s:
            last_beat = time.monotonic()
            yield ": heartbeat\n\n"
        await asyncio.sleep(timing.poll_s)
