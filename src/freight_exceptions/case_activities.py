"""Activities of the case workflow (M15.1, ADR-037). Plain dicts in and out.

They reuse the existing code and add no rule: `workflow.investigate` and `propose`, the M13.1
read tools through `timeline.fetch`, the M13.3 analysis, the M14.1 summary prompt and answer
check, and the existing approvals table. None of them writes to an outside system. The only
writes are to our own database: the case rows (`save_case`), audit events and, when a case is
escalated, its state."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from temporalio import activity

from .agent import (
    SUMMARY_PROMPT,
    Run,
    _schema,
    add_delay_section,
    catalogue,
    check_answer,
    summary_prompt,
)
from .agent import delay_line as make_delay_line
from .api import AS_OF_MAX_YEARS_AFTER_ENTRY, EXCEPTION_TYPE, _years_after
from .audit import canonical, sha256
from .case_decision import decide
from .case_store import save_case
from .modelio import NavBackend, NavRequest
from .orm import AuditEventRow, CaseRow
from .repositories import (
    ApprovalRepository,
    AuditRepository,
    CaseRepository,
    ProposalRepository,
    RateRepository,
)
from .settlement import FreeTimeRule
from .timeline import Records, analyse, fetch
from .workflow import ALLOWED, Case, State, investigate, load_scenario, propose


class CaseExists(Exception):
    """The case_ref is already stored and was not created by this workflow."""


class CaseActivities:
    def __init__(
        self,
        engine: Engine,
        data_dir: Path,
        tms: Any,
        terminal: Any,
        backend: NavBackend,
        executor: Any,
    ):
        self.executor = executor  # ExecuteActivities (case_execute.py): the only write path
        self.engine = engine
        self.data_dir = Path(data_dir)
        self.tms = tms
        self.terminal = terminal
        self.backend = backend

    # ------------------------------------------------------------ helpers

    def _investigated(self, session: Session, t: dict) -> tuple[Case, dict, date]:
        sc = load_scenario(self.data_dir / t["scenario"])
        as_of = date.fromisoformat(t["as_of"])
        case = Case(t["case_ref"], t["container_no"], EXCEPTION_TYPE)
        investigate(
            case,
            sc,
            RateRepository(session).table(),
            self.data_dir / "tariff_tree_subset.json",
            as_of,
        )
        return case, sc, as_of

    # ------------------------------------------------------------ activities

    @activity.defn(name="triage")
    def triage(self, inp: dict) -> dict:
        name = inp["scenario"]
        if Path(name).name != name or not (self.data_dir / name / "shipment.json").is_file():
            raise ValueError(f"unknown scenario {name!r}")
        ship = load_scenario(self.data_dir / name)["shipment"]
        as_of = date.fromisoformat(inp["as_of"]) if inp.get("as_of") else None
        as_of = as_of or date.fromisoformat(ship["as_of"])
        latest = _years_after(date.fromisoformat(ship["entry_date"]), AS_OF_MAX_YEARS_AFTER_ENTRY)
        if as_of > latest:
            raise ValueError(f"as_of is more than {AS_OF_MAX_YEARS_AFTER_ENTRY} years after entry")
        return {
            "case_ref": inp["case_ref"],
            "scenario": name,
            "as_of": as_of.isoformat(),
            "container_no": ship["container_no"],
        }

    @activity.defn(name="read_terminal")
    def read_terminal(self, t: dict) -> dict:
        return asyncio.run(fetch(self.tms, self.terminal, t["container_no"])).to_dict()

    @activity.defn(name="investigate")
    def investigate(self, t: dict) -> dict:
        with Session(self.engine) as session:
            case, _, _ = self._investigated(session, t)
        if case.state is State.WAITING_DOCS:
            return {
                "status": "waiting_docs",
                "reason": f"missing documents {case.context['missing_docs']}",
            }
        if case.state is State.ESCALATED:
            return {"status": "escalated", "reason": case.audit.entries[-1]["data"].get("why", "")}
        return {"status": "running", "reason": None}

    @activity.defn(name="propose")
    def propose(self, t: dict, records: dict) -> dict:
        wid = activity.info().workflow_id
        with Session(self.engine) as session:
            case, sc, as_of = self._investigated(session, t)
            if case.state is not State.INVESTIGATING:
                raise ValueError(f"investigate now gives {case.state.value}, not INVESTIGATING")
            propose(case, sc)
            rule = FreeTimeRule.from_json(sc["contract"]["free_time"])
            run = Run(
                t["case_ref"], case, sc, as_of, analyse(Records.from_dict(records), rule, as_of)
            )
            add_delay_section(run)
            row = CaseRepository(session).get(t["case_ref"])
            if row is None:
                try:
                    row = save_case(
                        session,
                        t["case_ref"],
                        t["scenario"],
                        sc,
                        case,
                        as_of,
                        actor="workflow",
                        extra={"workflow_id": wid},
                    )
                    session.commit()
                except IntegrityError:  # a competing writer won the unique case_ref
                    session.rollback()
                    row = CaseRepository(session).get(t["case_ref"])
            if not self._created_by(session, row, wid):
                raise CaseExists(f"case {t['case_ref']!r} already exists")
            prop = ProposalRepository(session).latest(row.id)
            return {
                "proposal_id": prop.id,
                "case_state": row.state,
                "actions": [
                    {
                        "index": i,
                        "action_type": a["action_type"],
                        "risk": a["risk"],
                        "payload_hash": sha256(canonical(a["payload"])),
                    }
                    for i, a in enumerate(prop.actions)
                ],
                "facts": catalogue(case, run.analysis),
                "delay_line": make_delay_line(run.analysis),
            }

    @staticmethod
    def _created_by(session: Session, row: Optional[CaseRow], workflow_id: str) -> bool:
        if row is None:
            return False
        ev = session.scalars(
            sa.select(AuditEventRow)
            .where(AuditEventRow.case_id == row.id, AuditEventRow.event == "case_created")
            .order_by(AuditEventRow.seq)
        ).first()
        return (
            ev is not None and ev.actor == "workflow" and ev.data.get("workflow_id") == workflow_id
        )

    @activity.defn(name="summarise")
    def summarise(self, inp: dict) -> dict:
        """One model call, never retried by Temporal (the workflow sets one attempt). A bad answer
        is returned as a reason, not raised: the workflow escalates it."""
        facts, line = inp["facts"], inp["delay_line"]
        text, sha = summary_prompt(facts, line)
        result = self.backend.navigate(NavRequest(text, SUMMARY_PROMPT, _schema()))
        if result.error:
            return {"ok": False, "reason": f"summary model call failed: {result.error}"}
        try:
            answer = check_answer(result.text, facts)
        except ValueError as e:
            return {"ok": False, "reason": str(e)}
        call = {
            "backend": result.backend,
            "model": result.model,
            "model_digest": result.model_digest,
            "prompt_version": SUMMARY_PROMPT,
            "prompt_sha256": sha,
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
        }
        hypotheses = [{"text": h.text, "would_check": h.would_check} for h in answer.hypotheses]
        with Session(self.engine) as session:
            row = CaseRepository(session).get(inp["case_ref"])
            AuditRepository(session).append(
                row.id,
                "agent",
                "case_summary",
                {**call, "fact_ids": answer.fact_ids, "hypotheses": hypotheses},
            )
            session.commit()
        return {"ok": True, "reason": None, "fact_ids": answer.fact_ids}

    @activity.defn(name="load_decisions")
    def load_decisions(self, case_ref: str) -> dict:
        with Session(self.engine) as session:
            row = CaseRepository(session).get(case_ref)
            prop = ProposalRepository(session).latest(row.id)
            actions = [
                {"index": i, "payload_hash": sha256(canonical(a["payload"]))}
                for i, a in enumerate(prop.actions)
            ]
            approvals = [
                {
                    "action_index": a.action_index,
                    "decision": a.decision,
                    "payload_hash": a.payload_hash,
                    "revoked": a.revoked_at is not None,
                }
                for a in ApprovalRepository(session).list_for_proposal(prop.id)
            ]
            return decide(actions, approvals)

    @activity.defn(name="escalate_case")
    def escalate_case(self, inp: dict) -> dict:
        """Move our own case row to ESCALATED with the reason. Idempotent."""
        with Session(self.engine) as session:
            row = CaseRepository(session).get(inp["case_ref"])
            if row.state == State.ESCALATED.value:
                return {"state": row.state}
            frm = State(row.state)
            if State.ESCALATED not in ALLOWED[frm]:
                raise ValueError(f"{frm.value} -> ESCALATED not allowed")
            AuditRepository(session).append(
                row.id,
                "workflow",
                "state_change",
                {"from": frm.value, "to": State.ESCALATED.value, "why": inp["reason"]},
            )
            row.state = State.ESCALATED.value
            session.commit()
            return {"state": row.state}

    def all(self) -> list:
        return [
            self.triage,
            self.read_terminal,
            self.investigate,
            self.propose,
            self.summarise,
            self.load_decisions,
            self.escalate_case,
            *self.executor.all(),
        ]
