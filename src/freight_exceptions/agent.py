"""Triage-and-investigate agent (M14.1, ADR-035): a fixed LangGraph graph that only orchestrates.

Classification (BM25 + legal-note check), money, settlement and the delay-cause timeline stay in
the existing deterministic code. The model writes no amount, picks no HTS code and sets no cause:
it picks fact ids and adds labelled hypotheses. Terminal records are read through the M13.1 read
tools only. There is no write tool in this module, and it cannot create or approve an approval:
the graph stops at an interrupt and waits for a human. A case it cannot finish is escalated with a
reason (ADR-029). Tool and document text is data (rule 7)."""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Optional, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .modelio import NavBackend, NavRequest, call_cost_usd
from .rates import RateTable
from .settlement import FreeTimeRule
from .tariff_tree import load_nav_prompt
from .timeline import DelayAnalysis, analyse, fetch
from .tracing import Tracer, maybe_span
from .workflow import Case, State, investigate, load_scenario, propose

SUMMARY_PROMPT = "case_summary/v1"
NODES = (
    "triage",
    "read_terminal",
    "investigate",
    "propose",
    "summarise",
    "await_human",
    "escalate",
)
# Design choice (ADR-035): the graph has no cycle, so a path runs each node at most once. LangGraph
# counts one step per node; the limit is the node count plus one, not a library default.
RECURSION_LIMIT = len(NODES) + 1

HTS_LIKE = re.compile(r"\b\d{4}(?:\.?\d{2}){1,3}\b")
MONEY_LIKE = re.compile(r"(?:\$|USD|US\$)\s*\d|\b\d[\d,]*\.\d{2}\b")
# Design choice (ADR-036): the words test_timeline.py checks the delay analysis for; a hypothesis
# that names fault or liability is escalated, because only a human decides that (ADR-021).
LIABILITY_WORDS = ("liable", "liability", "fault", "blame", "responsible", "owes")
LIABILITY_LIKE = re.compile(r"\b(?:" + "|".join(LIABILITY_WORDS) + r")\b", re.I)


class Hypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    text: str = Field(min_length=1)
    would_check: str = Field(min_length=1)


class SummaryAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    fact_ids: list[str]
    hypotheses: list[Hypothesis]


class AgentState(TypedDict):
    case_id: str
    scenario_dir: str
    as_of: Optional[str]
    exception_type: str
    status: str  # running | escalate | escalated | waiting_docs | awaiting_human | handed_off
    reason: Optional[str]


@dataclass
class Run:
    """Everything that is not plain data stays here, outside the checkpointed graph state."""

    case_id: str
    case: Optional[Case] = None
    scenario: Optional[dict] = None
    as_of: Optional[date] = None
    analysis: Optional[DelayAnalysis] = None
    delay_cause: Optional[dict] = None
    summary: Optional[dict] = None
    status: str = "running"
    reason: Optional[str] = None
    decision_ref: Optional[str] = None
    notes: list[str] = field(default_factory=list)
    trace: Optional[Tracer] = None  # set by Agent.start; the case_activities path has none


def delay_line(analysis: DelayAnalysis) -> str:
    """The delay cause as one line, built from the M13.3 result only."""
    o = analysis.overall
    phrase = {
        "confirmed": f"confirmed blocker {o.type}",
        "likely": f"likely blocker {o.type} (rests on absence of a record, not confirmed)",
        "unknown": "cause not established",
        "no_delay": "no chargeable delay",
    }[o.kind]
    return f"Delay cause (M13.3): {phrase}. {o.reason}"


def _ref_text(tool: str, source: str) -> str:
    return f"{tool}:{source}"


def catalogue(case: Case, analysis: DelayAnalysis) -> list[dict]:
    """The facts the model may pick from: each has an id, a text and at least one reference."""
    items: list[tuple[str, list[str]]] = []
    for f in case.findings:
        if f.severity != "info":
            items.append((f"{f.rule_id}: {f.message}", list(f.evidence)))
    for fact in analysis.facts:
        items.append((fact.text, [_ref_text(r.tool, r.text()) for r in fact.refs]))
    dem = case.context["demurrage"]
    items.append(
        (
            f"Last free day {dem.last_free_day}; {dem.chargeable_days} chargeable days so far",
            ["tool:settlement.demurrage"],
        )
    )
    cited = [(text, refs) for text, refs in items if refs]
    return [{"id": f"F{i}", "text": text, "refs": refs} for i, (text, refs) in enumerate(cited, 1)]


def add_delay_section(run: Run) -> None:
    """The delay-cause section and the open questions it implies. Nothing here changes an
    amount or an action."""
    case, a = run.case, run.analysis
    assert case is not None and case.proposal is not None and a is not None
    run.delay_cause = {"statement": delay_line(a), "analysis": a.to_dict()}
    if a.overall.kind == "unknown":
        case.proposal.open_questions.append(
            f"Delay cause not established: {a.overall.reason} (human review)"
        )
    feed = a.pickup
    known = case.context.get("picked_up")
    if feed is not None and feed != known:
        gate = next((f for f in a.facts if f.text.startswith("Container left")), None)
        ids = ", ".join(r.source_id for r in gate.refs) if gate else "?"
        have = f"case events show GATE_OUT on {known}" if known else "case events have none"
        case.proposal.open_questions.append(
            f"Terminal feed shows GATE_OUT {ids} on {feed}; {have}; demurrage stays computed "
            f"to as_of {run.as_of} (amount not changed)"
        )
    case.audit.append(
        case.case_id,
        "agent",
        "delay_cause",
        {
            "statement": run.delay_cause["statement"],
            "overall": run.delay_cause["analysis"]["overall"],
        },
    )


def fence_safe(value: str) -> str:
    """Make a data value unable to produce a fence tag: NFKC first (so fullwidth and other
    compatibility forms of < and > become plain ones), then both brackets are replaced. Applied
    where the prompt is built, to every data value, not per field."""
    return unicodedata.normalize("NFKC", value).replace("<", "\u2039").replace(">", "\u203a")


def summary_prompt(facts: list[dict], line: str) -> tuple[str, str]:
    template, sha = load_nav_prompt(SUMMARY_PROMPT)
    values = {
        "schema": json.dumps(SummaryAnswer.model_json_schema(), sort_keys=True),
        "delay_cause": fence_safe(line),
        "facts": fence_safe(
            "\n".join(f"{f['id']}: {f['text']} [{'; '.join(f['refs'])}]" for f in facts)
        ),
    }
    text = re.sub(r"\{(schema|delay_cause|facts)\}", lambda m: values[m.group(1)], template)
    return text, sha


def check_answer(text: str, facts: list[dict]) -> SummaryAnswer:
    """Strict, no repair. Raises ValueError with the reason."""
    try:
        answer = SummaryAnswer.model_validate_json(text)
    except ValidationError as e:
        raise ValueError(f"summary answer fails the schema: {e.error_count()} error(s)") from None
    known = {f["id"] for f in facts}
    for fid in answer.fact_ids:
        if fid not in known:
            raise ValueError(f"summary names fact {fid!r}, which was not offered")
    if len(set(answer.fact_ids)) != len(answer.fact_ids):
        raise ValueError("summary names a fact twice")
    for h in answer.hypotheses:
        for part in (h.text, h.would_check):
            if HTS_LIKE.search(part) or MONEY_LIKE.search(part):
                raise ValueError("a hypothesis contains a tariff code or an amount")
            if LIABILITY_LIKE.search(part):
                raise ValueError("a hypothesis names fault or liability")
    return answer


class Agent:
    def __init__(
        self,
        rates: RateTable,
        tree_path: str | Path,
        tms: Any,
        terminal: Any,
        backend: NavBackend,
    ):
        self.rates = rates
        self.tree_path = tree_path
        self.tms = tms
        self.terminal = terminal
        self.backend = backend
        self.runs: dict[str, Run] = {}
        # In memory: a paused case can be resumed only in this process. Durable resume is M15.
        self.graph = self._build().compile(checkpointer=InMemorySaver())

    # ------------------------------------------------------------ graph

    def _build(self) -> StateGraph:
        g = StateGraph(AgentState)
        for name in NODES:
            g.add_node(name, self._traced(name, getattr(self, f"_{name}")))
        g.add_edge(START, "triage")
        for name, nxt in (
            ("triage", "read_terminal"),
            ("read_terminal", "investigate"),
            ("investigate", "propose"),
            ("propose", "summarise"),
            ("summarise", "await_human"),
        ):
            g.add_conditional_edges(name, self._route(nxt), [nxt, "escalate", END])
        g.add_conditional_edges("await_human", self._route(END), ["escalate", END])
        g.add_edge("escalate", END)
        return g

    def _traced(self, name: str, fn):
        """One `step` span per node (ADR-043). The span keeps the outcome label, never the reason
        text, which can carry document values."""

        def node(state: AgentState) -> dict:
            with maybe_span(self.runs[state["case_id"]].trace, name, "step") as span:
                try:
                    out = fn(state)
                except GraphInterrupt:
                    span.status = "interrupted"
                    raise
                outcome = out.get("status")
                span.set(outcome=outcome)
                if outcome == "escalate":
                    span.status = "error"
                return out

        return node

    @staticmethod
    def _route(nxt: str):
        def route(state: AgentState) -> str:
            if state["status"] == "escalate":
                return "escalate"
            return nxt if state["status"] == "running" else END

        return route

    def _stop(self, reason: str) -> dict:
        return {"status": "escalate", "reason": reason}

    def _guard(self, name: str, fn, state: AgentState) -> dict:
        try:
            return fn(state, self.runs[state["case_id"]])
        except Exception as e:  # noqa: BLE001 - any failure of a step is an escalation with a reason
            trace = self.runs[state["case_id"]].trace
            if trace is not None:
                trace.fail(e)
            return self._stop(f"{name} failed: {type(e).__name__}: {e}")

    def _triage(self, state: AgentState) -> dict:
        def step(state: AgentState, run: Run) -> dict:
            run.scenario = load_scenario(state["scenario_dir"])
            ship = run.scenario["shipment"]
            run.as_of = date.fromisoformat(state["as_of"] or ship["as_of"])
            run.case = Case(state["case_id"], ship["container_no"], state["exception_type"])
            return {"status": "running"}

        return self._guard("triage", step, state)

    def _read_terminal(self, state: AgentState) -> dict:
        def step(state: AgentState, run: Run) -> dict:
            sc = run.scenario
            container = sc["shipment"]["container_no"]
            rec = asyncio.run(fetch(self.tms, self.terminal, container, run.trace))
            rule = FreeTimeRule.from_json(sc["contract"]["free_time"])
            run.analysis = analyse(rec, rule, run.as_of)
            return {"status": "running"}

        return self._guard("read_terminal", step, state)

    def _investigate(self, state: AgentState) -> dict:
        def step(state: AgentState, run: Run) -> dict:
            investigate(run.case, run.scenario, self.rates, self.tree_path, run.as_of)
            if run.case.state is State.WAITING_DOCS:
                return {
                    "status": "waiting_docs",
                    "reason": f"missing documents {run.case.context['missing_docs']}",
                }
            if run.case.state is State.ESCALATED:
                why = run.case.audit.entries[-1]["data"].get("why", "escalated")
                return {"status": "escalated", "reason": why}
            return {"status": "running"}

        return self._guard("investigate", step, state)

    def _propose(self, state: AgentState) -> dict:
        def step(state: AgentState, run: Run) -> dict:
            propose(run.case, run.scenario)
            add_delay_section(run)
            return {"status": "running"}

        return self._guard("propose", step, state)

    def _summarise(self, state: AgentState) -> dict:
        def step(state: AgentState, run: Run) -> dict:
            facts = catalogue(run.case, run.analysis)
            line = delay_line(run.analysis)
            text, sha = summary_prompt(facts, line)
            with maybe_span(
                run.trace,
                "summary_model",
                "model",
                backend=self.backend.name,
                prompt_version=SUMMARY_PROMPT,
                prompt_sha256=sha,
            ) as span:
                result = self.backend.navigate(NavRequest(text, SUMMARY_PROMPT, _schema()))
                cost, basis = call_cost_usd(self.backend, result.tokens_in, result.tokens_out)
                span.set(
                    model=result.model,
                    model_digest=result.model_digest,
                    tokens_in=result.tokens_in,
                    tokens_out=result.tokens_out,
                    cost_usd="n/a" if cost is None else str(cost),
                    cost_basis=basis,
                    call_failed=bool(result.error),
                )
                if result.error:
                    span.status = "error"
            if result.error:
                return self._stop(f"summary model call failed: {result.error}")
            try:
                answer = check_answer(result.text, facts)
            except ValueError as e:
                return self._stop(str(e))
            by_id = {f["id"]: f for f in facts}
            call = {
                "backend": result.backend,
                "model": result.model,
                "model_digest": result.model_digest,
                "prompt_version": SUMMARY_PROMPT,
                "prompt_sha256": sha,
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
            }
            run.summary = {
                "delay_cause": line,  # written by code, never by the model
                "facts": [by_id[i] for i in answer.fact_ids],
                "hypotheses": [
                    {"text": f"Hypothesis: {h.text}", "would_check": h.would_check}
                    for h in answer.hypotheses
                ],
                "call": call,
            }
            run.case.audit.append(
                run.case.case_id,
                "agent",
                "case_summary",
                {**call, "fact_ids": answer.fact_ids, "hypotheses": len(answer.hypotheses)},
            )
            return {"status": "running"}

        return self._guard("summarise", step, state)

    def _await_human(self, state: AgentState) -> dict:
        run = self.runs[state["case_id"]]
        case = run.case
        answer = interrupt(
            {
                "case_id": case.case_id,
                "state": case.state.value,
                "actions": [
                    {"action_type": a.action_type, "risk": a.risk, "role": a.required_role}
                    for a in case.proposal.actions
                ],
                "delay_cause": run.summary["delay_cause"],
            }
        )
        ref = answer.get("decision_ref") if isinstance(answer, dict) else None
        if not isinstance(ref, str) or not ref.strip():
            return self._stop("resume without a decision_ref")
        # A note of the human's decision, nothing more: no approval is created or checked here.
        case.audit.append(case.case_id, "agent", "human_decision_noted", {"decision_ref": ref})
        run.decision_ref = ref
        return {"status": "handed_off"}

    def _escalate(self, state: AgentState) -> dict:
        run = self.runs[state["case_id"]]
        reason = state["reason"] or "agent could not finish"
        case = run.case
        if case is not None and case.state is not State.ESCALATED:
            case.context["agent_escalation"] = reason
            case.move(State.ESCALATED, "agent", reason)
        return {"status": "escalated", "reason": reason}

    # ------------------------------------------------------------ use

    def _config(self, case_id: str) -> dict:
        return {"configurable": {"thread_id": case_id}, "recursion_limit": RECURSION_LIMIT}

    def _sync(self, run: Run, out: dict) -> Run:
        if "__interrupt__" in out:
            run.status, run.reason = "awaiting_human", None
        else:
            run.status, run.reason = out["status"], out.get("reason")
        return run

    def start(
        self,
        scenario_dir: str | Path,
        as_of: Optional[date] = None,
        exception_type: str = "CUSTOMS_HOLD",
        case_id: Optional[str] = None,
    ) -> Run:
        case_id = case_id or Path(scenario_dir).name
        if case_id in self.runs:
            raise ValueError(f"case {case_id} already started")
        run = self.runs[case_id] = Run(case_id, trace=Tracer(case_id))
        with maybe_span(run.trace, "run", "run", phase="start") as root:
            out = self.graph.invoke(
                {
                    "case_id": case_id,
                    "scenario_dir": str(scenario_dir),
                    "as_of": as_of.isoformat() if as_of else None,
                    "exception_type": exception_type,
                    "status": "running",
                    "reason": None,
                },
                self._config(case_id),
            )
            if "__interrupt__" in out:
                root.status = "interrupted"
        return self._sync(run, out)

    def resume(self, case_id: str, decision_ref: str) -> Run:
        run = self.runs[case_id]
        if run.status != "awaiting_human":
            raise ValueError(f"case {case_id} is {run.status}, not awaiting a human")
        with maybe_span(run.trace, "run", "run", phase="resume"):
            out = self.graph.invoke(
                Command(resume={"decision_ref": decision_ref}), self._config(case_id)
            )
        return self._sync(run, out)


def _schema() -> dict:
    return SummaryAnswer.model_json_schema()
