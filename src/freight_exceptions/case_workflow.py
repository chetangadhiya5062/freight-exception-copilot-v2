"""Case workflow on Temporal (M15.1, ADR-037).

Runs triage, read_terminal, investigate, propose and summarise as activities, then waits for the
human decision. The wait is woken by the `approval_decided` signal, but the signal carries no data
and is never trusted (rule 7): every wake-up, and a timer, re-read the approvals table through the
`load_decisions` activity. A lost signal can therefore never strand a case.

Result of the run: `resolved`, `verification_failed`, `rejected`, `escalated` or `waiting_docs`.
Once every action is decided and at least one is approved, the workflow executes (M15.2, ADR-038):
`begin_execute` writes the outbox in the decision transaction, then each action is sent by
`execute_action`, which gets ONE attempt (rule 5). After any failure `check_status` asks the target;
only if it does not know the key is the same key sent again, at most MAX_SEND_ROUNDS times. An
action nobody can confirm is given up (`failed` or `unknown`) and the case is escalated: nothing is
left pending. Activities are called by name, so the workflow sandbox imports nothing but
temporalio and this module never touches the target."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any, Optional

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

# Design choices (ADR-037); no source in the docs gives these numbers.
RECHECK_INTERVAL = timedelta(hours=1)
ACTIVITY_TIMEOUT = timedelta(seconds=60)
MAX_ATTEMPTS = 5
# Python exception class names (Temporal's error type) that a retry cannot fix.
NON_RETRYABLE = [
    "RateNotFound",
    "TimelineError",
    "ValueError",
    "PickupError",
    "CaseExists",
    "KeyError",
    "ValidationError",
]
# Design choice (ADR-038): sends of one action, each preceded by a status check.
MAX_SEND_ROUNDS = 3
READ_RETRY = RetryPolicy(maximum_attempts=MAX_ATTEMPTS, non_retryable_error_types=NON_RETRYABLE)
# The model answer is never retried by Temporal (M14.1: strict answer, no repair, no retry).
ONE_ATTEMPT = RetryPolicy(maximum_attempts=1)


@workflow.defn(name="CaseWorkflow")
class CaseWorkflow:
    def __init__(self) -> None:
        self._woken = False
        self._status = "starting"
        self._decision: Optional[dict[str, Any]] = None
        self._last_error: Optional[str] = None

    @workflow.signal(name="approval_decided")
    def approval_decided(self, note: Optional[str] = None) -> None:
        """Wake the wait. The argument, if any, is ignored."""
        self._woken = True

    @workflow.query(name="status")
    def status(self) -> dict:
        return {
            "status": self._status,
            "decision": self._decision,
            "last_error": self._last_error,
        }

    async def _act(
        self,
        name: str,
        arg: Any,
        *more: Any,
        retry: RetryPolicy = READ_RETRY,
        timeout: timedelta = ACTIVITY_TIMEOUT,
    ) -> Any:
        return await workflow.execute_activity(
            name, args=[arg, *more], start_to_close_timeout=timeout, retry_policy=retry
        )

    @staticmethod
    def _cannot_be_fixed_by_retry(e: ActivityError) -> bool:
        c = e.cause
        return isinstance(c, ApplicationError) and (c.non_retryable or c.type in NON_RETRYABLE)

    def _end(self, result: str, reason: Optional[str], case_ref: str, **extra: Any) -> dict:
        self._status = result
        return {"result": result, "reason": reason, "case_ref": case_ref, **extra}

    async def _escalate(self, case_ref: str, reason: str) -> dict:
        """Escalate the stored case row, then end. The reason is kept even if this fails."""
        try:
            await self._act("escalate_case", {"case_ref": case_ref, "reason": reason})
        except ActivityError as e:
            reason = f"{reason} (case row not moved: {e.cause})"
        return self._end("escalated", reason, case_ref)

    async def _send(self, item: dict) -> dict:
        """One action: send once, ask the target after any failure, send again with the same key
        only when the target says it does not know the key."""
        for _ in range(MAX_SEND_ROUNDS):
            try:
                return await self._act("execute_action", item, retry=ONE_ATTEMPT)
            except ActivityError:
                pass
            try:
                checked = await self._act("check_status", item)
            except ActivityError as e:
                # no answer from the target: sending again could write twice
                return {"result": "unknown", "reason": f"status check failed: {e.cause}"}
            if checked["result"] != "absent":
                return checked
        return {"result": "unknown", "reason": f"not confirmed after {MAX_SEND_ROUNDS} sends"}

    async def _execute(self, case_ref: str, proposal_id: int) -> dict:
        self._status = "executing"
        try:
            items = await self._act("begin_execute", case_ref)
        except ActivityError as e:
            return await self._escalate(case_ref, f"begin_execute failed: {e.cause}")
        problems = []
        for item in items:
            if item["status"] == "done":
                continue
            r = await self._send(item)
            if r["result"] == "applied":
                continue
            kind = "unknown" if r["result"] == "unknown" else "failed"
            problems.append(f"action {item['action_index']} {item['action_type']}: {r['reason']}")
            try:
                await self._act("give_up", item, kind, r["reason"])
            except ActivityError as e:
                problems.append(f"give_up failed: {e.cause}")
        if problems:
            return await self._escalate(case_ref, "; ".join(problems))
        self._status = "verifying"
        try:
            v = await self._act("verify", case_ref)
        except ActivityError as e:
            return await self._escalate(case_ref, f"verify failed: {e.cause}")
        if v["outcome"] == "resolved":
            return self._end("resolved", None, case_ref, proposal_id=proposal_id)
        return self._end(
            "verification_failed",
            f"target differs: {v['failed']}",
            case_ref,
            proposal_id=proposal_id,
        )

    @workflow.run
    async def run(self, inp: dict) -> dict:
        case_ref = inp["case_ref"]
        summarise_timeout = timedelta(seconds=inp["summarise_timeout_s"])
        try:
            t = await self._act("triage", inp)
            records = await self._act("read_terminal", t)
            inv = await self._act("investigate", t)
            if inv["status"] != "running":
                return self._end(inv["status"], inv["reason"], case_ref)
            prop = await self._act("propose", t, records)
        except ActivityError as e:
            return self._end("escalated", f"{e.cause}", case_ref)

        self._status = "summarising"
        try:
            summary = await self._act(
                "summarise",
                {"case_ref": case_ref, "facts": prop["facts"], "delay_line": prop["delay_line"]},
                retry=ONE_ATTEMPT,
                timeout=summarise_timeout,
            )
        except ActivityError as e:
            return await self._escalate(case_ref, f"summarise failed: {e.cause}")
        if not summary["ok"]:
            return await self._escalate(case_ref, summary["reason"])

        while True:
            self._woken = False  # a signal during the read below sets it again: no lost wake-up
            d = None
            try:
                d = await self._act("load_decisions", case_ref)
            except ActivityError as e:
                if self._cannot_be_fixed_by_retry(e):
                    return await self._escalate(case_ref, f"load_decisions failed: {e.cause}")
                # A retryable failure (for example the database is briefly down) must not end the
                # case: ending it would block a restart (REJECT_DUPLICATE). Say so in the status
                # and read again at the next signal or RECHECK_INTERVAL.
                self._last_error = f"load_decisions: {e.cause}"
            if d is not None:
                self._last_error = None
                self._decision = d
                if d["outcome"] == "escalate":
                    return await self._escalate(case_ref, d["reason"])
                if d["outcome"] == "approved_pending_execution":
                    return await self._execute(case_ref, prop["proposal_id"])
                if d["outcome"] != "waiting":
                    return self._end(
                        d["outcome"], d["reason"], case_ref, proposal_id=prop["proposal_id"]
                    )
            self._status = "awaiting_approval"
            try:
                await workflow.wait_condition(lambda: self._woken, timeout=RECHECK_INTERVAL)
            except asyncio.TimeoutError:
                pass
