"""Case workflow: explicit state machine, approval gate bound to payload hashes,
idempotent execution against a mock tool server, and post-action verification.

In the MVP this logic moves into a durable workflow engine (e.g. Temporal) and
the mock tools become MCP servers; the contracts stay the same.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .audit import AuditLog, canonical, sha256
from .dd_invoice import check_invoice
from .models import Document, Finding, Proposal, ProposedAction
from .rates import RateEntry, RateNotFound, RateTable, hts10
from .reconcile import reconcile, weight_odd_one_out
from .settlement import FreeTimeRule, demurrage, duty, hmf, mpf
from .tariff_tree import (
    Candidate,
    Node,
    ProductFacts,
    SearchResult,
    check_constraints,
    load_tree,
    terms,
)


class State(str, Enum):
    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    WAITING_DOCS = "WAITING_DOCS"
    PROPOSED = "PROPOSED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


ALLOWED = {
    State.OPEN: {State.INVESTIGATING, State.ESCALATED},
    State.INVESTIGATING: {State.WAITING_DOCS, State.PROPOSED, State.ESCALATED},
    State.WAITING_DOCS: {State.INVESTIGATING, State.ESCALATED},
    State.PROPOSED: {State.AWAITING_APPROVAL, State.ESCALATED},
    State.AWAITING_APPROVAL: {State.EXECUTING, State.INVESTIGATING, State.ESCALATED},
    State.EXECUTING: {State.VERIFYING, State.ESCALATED},
    State.VERIFYING: {State.RESOLVED, State.INVESTIGATING, State.ESCALATED},
    State.RESOLVED: set(),
    State.ESCALATED: {State.INVESTIGATING},
}

REQUIRED_DOCS = {"commercial_invoice", "packing_list", "house_bl", "entry_summary_draft"}


class InvalidTransition(RuntimeError):
    pass


class ApprovalError(PermissionError):
    pass


def payload_hash(payload: dict) -> str:
    return sha256(canonical(payload))


def idempotency_key(case_id: str, action_type: str, payload: dict) -> str:
    return sha256(canonical({"case": case_id, "type": action_type, "payload": payload}))[:32]


@dataclass
class Approval:
    action_index: int
    approver: str
    role: str
    decision: str  # approve | reject
    payload_hash: str
    licence_id: Optional[str] = None
    decided_at: Optional[datetime] = None
    id: int = 0


DECISIONS = ("approve", "reject")


# ------------------------------------------------------------------ mock tools


class MockToolServer:
    """Stands in for MCP servers (TMS, broker system, carrier). Writes are
    recorded by idempotency key; `timeout_after_apply` simulates the classic
    'did it go through?' failure."""

    def __init__(self, timeout_after_apply: Optional[set[str]] = None):
        self.applied: dict[str, dict] = {}
        self.timeout_after_apply = set(timeout_after_apply or set())
        self.calls: list[tuple[str, str]] = []

    def execute(self, action_type: str, payload: dict, idem_key: str) -> dict:
        self.calls.append((action_type, idem_key))
        if idem_key in self.applied:  # server-side idempotency
            return {"status": "already_applied", "ref": self.applied[idem_key]["ref"]}
        ref = f"{action_type.upper()}-{len(self.applied) + 1:04d}"
        self.applied[idem_key] = {"action_type": action_type, "payload": payload, "ref": ref}
        if action_type in self.timeout_after_apply:
            self.timeout_after_apply.discard(action_type)
            raise TimeoutError(f"{action_type}: no response (but the write was applied)")
        return {"status": "applied", "ref": ref}

    def status(self, idem_key: str) -> Optional[dict]:
        return self.applied.get(idem_key)


# ------------------------------------------------------------------ case


@dataclass
class Case:
    case_id: str
    container_no: str
    exception_type: str
    state: State = State.OPEN
    findings: list[Finding] = field(default_factory=list)
    proposal: Optional[Proposal] = None
    approvals: list[Approval] = field(default_factory=list)
    executions: dict[int, dict] = field(default_factory=dict)
    audit: AuditLog = field(default_factory=AuditLog)
    context: dict[str, Any] = field(default_factory=dict)

    def move(self, to: State, actor: str = "workflow", why: str = "") -> None:
        if to not in ALLOWED[self.state]:
            raise InvalidTransition(f"{self.state.value} -> {to.value} not allowed")
        self.audit.append(
            self.case_id,
            actor,
            "state_change",
            {"from": self.state.value, "to": to.value, "why": why},
        )
        self.state = to


# ------------------------------------------------------------------ steps


def load_scenario(folder: str | Path) -> dict:
    folder = Path(folder)

    def read(name: str) -> Any:
        return json.loads((folder / name).read_text(encoding="utf-8"), parse_float=Decimal)

    docs = []
    for p in sorted((folder / "documents").glob("*.json")):
        doc = Document.from_json(json.loads(p.read_text(encoding="utf-8"), parse_float=Decimal))
        doc.source_sha256 = hashlib.sha256(p.read_bytes()).hexdigest()
        docs.append(doc)
    return {
        "shipment": read("shipment.json"),
        "events": read("events.json"),
        "contract": read("contract.json"),
        "dd_invoice": read("dd_invoice.json"),
        "product": read("product_facts.json"),
        "documents": docs,
    }


class PickupError(ValueError):
    pass


def picked_up_on(events: list[dict], terminal_tz: Optional[str]) -> Optional[date]:
    """The terminal-local date of the container's GATE_OUT, or None when there is none.

    Never guessed: a GATE_OUT without a UTC offset, a missing or unknown terminal time zone, or
    gate-outs on different local days raise PickupError."""
    gate_outs = [e for e in events if e.get("event") == "GATE_OUT"]
    if not gate_outs:
        return None
    if not terminal_tz:
        raise PickupError("GATE_OUT event but the shipment has no terminal_tz")
    try:
        tz = ZoneInfo(terminal_tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise PickupError(f"terminal_tz {terminal_tz!r} is not a known time zone") from None
    days = set()
    for e in gate_outs:
        ref = e.get("source_msg_id", "?")
        try:
            at = datetime.fromisoformat(e["occurred_at"])
        except (KeyError, TypeError, ValueError):
            raise PickupError(f"GATE_OUT {ref}: occurred_at is not an ISO time") from None
        if at.utcoffset() is None:
            raise PickupError(f"GATE_OUT {ref}: occurred_at has no UTC offset")
        days.add(at.astimezone(tz).date())
    if len(days) > 1:
        raise PickupError(f"conflicting GATE_OUT dates {sorted(str(d) for d in days)}")
    return days.pop()


def _path_to(root: Node, code: str) -> list[Node]:
    for c in root.children:
        if c.code == code:
            return [c]
        sub = _path_to(c, code)
        if sub:
            return [c] + sub
    return []


def _max_ranked() -> int:
    from .retrieval import MAX_RANKED

    return MAX_RANKED


def bm25_classify(
    tree: Node, facts: ProductFacts, as_of: date
) -> tuple[SearchResult, dict[str, list[str]]]:
    """BM25 ranks (retrieval.rank_bm25); the existing legal-note check then rejects candidates.
    Returns the result and, per candidate, the query terms that matched (the evidence)."""
    # retrieval imports score, which imports this module: import here, not at the top
    from .retrieval import BM25, leaf_documents, rank_bm25

    query = terms(facts.description)
    docs = {d.code: d.terms for d in leaf_documents(tree, as_of)}
    scores = dict(BM25(list(docs.items())).scores(query))
    candidates: list[Candidate] = []
    rejected: dict[str, str] = {}
    matched: dict[str, list[str]] = {}
    for code in rank_bm25(tree, facts.description, as_of):
        nodes = _path_to(tree, code)
        failed = next(
            ((n, why) for n in nodes for ok, why, _ in [check_constraints(n, facts)] if not ok),
            None,
        )
        if failed:
            rejected.setdefault(failed[0].code, "; ".join(failed[1]))
            continue
        unknown = [u for n in nodes for u in check_constraints(n, facts)[2]]
        hit = sorted(set(query) & set(docs[code]))
        matched[code] = hit
        reason = f"BM25 score {scores[code]:.2f}; matched: {', '.join(hit)}"
        candidates.append(
            Candidate(code, nodes[-1].description, [(code, reason)], scores[code], unknown)
        )
    return SearchResult(candidates, list(rejected.items()), 0), matched


def investigate(
    case: Case, scenario: dict, rates: RateTable, tree_path: str | Path, as_of: date
) -> Case:
    """Read-only investigation: everything here is safe to run without approval."""
    case.move(State.INVESTIGATING, "supervisor", "event classified as " + case.exception_type)
    docs: list[Document] = scenario["documents"]
    missing = REQUIRED_DOCS - {d.doc_type for d in docs}
    if missing:
        case.context["missing_docs"] = sorted(missing)
        case.move(State.WAITING_DOCS, "document_audit", f"missing {sorted(missing)}")
        return case

    # 1. reconcile documents
    case.findings = reconcile(docs)
    case.audit.append(
        case.case_id, "document_audit", "reconciled", [f.to_dict() for f in case.findings]
    )

    # 2. classification: BM25 ranking, then the legal-note check (ADR-028, R6)
    tree = load_tree(tree_path)
    p = scenario["product"]
    ship = scenario["shipment"]
    entry_date = date.fromisoformat(ship["entry_date"])
    sr, matched = bm25_classify(
        tree, ProductFacts(p["description"], p.get("attributes", {})), entry_date
    )
    case.context["classification"] = sr
    case.audit.append(
        case.case_id,
        "customs_compliance",
        "bm25_search",
        {
            # the audit store refuses floats, so the score is recorded as text
            "candidates": [(c.code, f"{c.score:.2f}", matched[c.code]) for c in sr.candidates],
            "rejected": sr.rejected,
            "max_ranked": _max_ranked(),
        },
    )
    if not sr.candidates:  # no usable candidate is never guessed (ADR-029)
        reason = "No tariff candidate with evidence after BM25 ranking and legal-note check"
        case.context["classification_error"] = reason
        case.move(State.ESCALATED, "customs_compliance", reason)
        return case

    # 3. deterministic settlement
    value = Decimal(str(ship["entered_value_usd"]))
    origin = ship["country_of_origin"]
    by_type = {d.doc_type: d for d in docs}
    declared = by_type["entry_summary_draft"].get("hts_code")
    if declared is None:
        reason = "No declared HTS in the entry summary draft"
        case.context["rate_error"] = reason
        case.move(State.ESCALATED, "settlement", reason)
        return case
    money: dict[str, Any] = {}
    rates_used: dict[str, list[RateEntry]] = {}
    try:
        d_declared = duty(rates, declared.value, value, entry_date, origin)
        money["duty_as_declared"] = d_declared.total_duty
        rates_used["duty_as_declared"] = d_declared.rates_used
        if sr.candidates:
            d_best = duty(rates, sr.candidates[0].code, value, entry_date, origin)
            money["duty_as_proposed"] = d_best.total_duty
            money["duty_delta"] = d_best.total_duty - d_declared.total_duty
            rates_used["duty_as_proposed"] = d_best.rates_used
        money["mpf"] = mpf(rates, value, entry_date)
        rates_used["mpf"] = [rates.lookup("fee:MPF", entry_date)]
        money["hmf"] = hmf(rates, value, entry_date)
        rates_used["hmf"] = [rates.lookup("fee:HMF", entry_date)]
    except RateNotFound as e:  # never fall back to a guess
        case.context["rate_error"] = str(e)
        case.move(State.ESCALATED, "settlement", str(e))
        return case

    try:
        picked_up = picked_up_on(scenario["events"], ship.get("terminal_tz"))
    except PickupError as e:  # no local date is assumed
        case.context["pickup_error"] = str(e)
        case.move(State.ESCALATED, "settlement", str(e))
        return case
    case.context["picked_up"] = picked_up

    try:
        rule = FreeTimeRule.from_json(scenario["contract"]["free_time"])
    except (ValueError, KeyError, TypeError, ArithmeticError) as e:  # a contract term is missing
        reason = f"free-time contract terms unreadable: {e!r}"
        case.context["contract_error"] = reason
        case.move(State.ESCALATED, "settlement", reason)
        return case
    discharge = date.fromisoformat(ship["discharged_on"])
    try:
        dem = demurrage(rule, discharge, as_of, picked_up)
        dd_check = check_invoice(scenario["dd_invoice"], rule, discharge, picked_up)
    except RateNotFound as e:  # a charged day with no tier
        case.context["rate_error"] = str(e)
        case.move(State.ESCALATED, "settlement", str(e))
        return case
    money["demurrage_accrued"] = dem.total
    if dem.next_day_rate is not None:
        money["demurrage_next_day"] = dem.next_day_rate
    case.context["demurrage"] = dem
    case.context["dd_check"] = dd_check
    case.context["money"] = money
    trace = {
        figure: [
            {"key": r.key, "valid_from": r.valid_from.isoformat(), "source": r.source} for r in used
        ]
        for figure, used in rates_used.items()
    }
    case.audit.append(case.case_id, "settlement", "computed", {**money, "rates_used": trace})
    return case


def propose(case: Case, scenario: dict) -> Case:
    ship = scenario["shipment"]
    by_rule = {f.rule_id: f for f in case.findings}
    actions: list[ProposedAction] = []
    sr = case.context["classification"]
    dem = case.context["demurrage"]
    dd = case.context["dd_check"]

    bl_findings = [
        f for f in case.findings if f.rule_id == "WEIGHT_VARIANCE" and "house_bl" in f.values
    ]
    weight_findings = [f for f in case.findings if f.rule_id == "WEIGHT_VARIANCE"]
    bl_is_odd = weight_odd_one_out(scenario["documents"]) == "house_bl"
    if bl_findings and bl_is_odd:
        f = bl_findings[-1]
        actions.append(
            ProposedAction(
                "request_bl_correction",
                "carrier",
                {
                    "bl_number": ship["house_bl"],
                    "field": "gross_weight_kg",
                    "current": f.values.get("house_bl"),
                    "requested": f.values.get("packing_list"),
                },
                "write",
                "coordinator",
                f.hypothesis or "B/L weight differs from packing list",
            )
        )
    mismatch = by_rule.get("HTS_MISMATCH")
    best = sr.candidates[0] if sr.candidates else None
    declared_hts = mismatch.values["entry_summary_draft"] if mismatch else None
    if mismatch and best and best.score > 0 and hts10(best.code) != hts10(declared_hts):
        actions.append(
            ProposedAction(
                "correct_entry_classification",
                "broker_system",
                {
                    "entry_no": ship["entry_no"],
                    "line": 1,
                    "from_hts": declared_hts,
                    "to_hts": best.code,
                    "mechanism": "amend before summary filing; PSC if already filed (300-day window, before liquidation)",
                },
                "regulated_write",
                "licensed_broker",
                f"BM25 rank 1 not rejected by legal notes (ADR-028): {best.path[0][1]}",
            )
        )
    if dd.disputable:
        actions.append(
            ProposedAction(
                "send_dd_dispute",
                "carrier",
                {
                    "invoice_id": dd.invoice_id,
                    "defects": dd.defects,
                    "dispute_by": dd.dispute_by.isoformat() if dd.dispute_by else None,
                },
                "write",
                "finance",
                "Invoice fails FMC billing-rule checks",
            )
        )
    actions.append(
        ProposedAction(
            "update_erp_status",
            "erp",
            {
                "container_no": case.container_no,
                "status": "HOLD_UNDER_RESOLUTION",
                "free_time_ended": str(dem.last_free_day),
            },
            "write",
            "coordinator",
            "Keep ERP in step with the case",
        )
    )

    facts = [f"{f.rule_id}: {f.message} {f.values}" for f in case.findings if f.severity != "info"]
    facts.append(f"Last free day {dem.last_free_day}; {dem.chargeable_days} chargeable days so far")
    if case.context.get("picked_up"):
        facts.append(
            f"Container picked up on {case.context['picked_up']} (GATE_OUT, terminal time)"
        )
    assumptions = [f.hypothesis for f in case.findings if f.hypothesis]
    if sr.candidates and sr.candidates[0].unknown_attributes:
        assumptions.append(
            "Unverified product attributes: " + ", ".join(sr.candidates[0].unknown_attributes)
        )
    open_questions = ["Has the entry summary already been filed? (decides amend vs PSC)"]
    if weight_findings and not bl_is_odd:
        open_questions.append(
            "Gross weights disagree; which document is wrong is not established (no B/L correction proposed)"
        )
    if dd.dispute_by is None:
        open_questions.append("Invoice date missing or unreadable: dispute deadline unknown")
    case.proposal = Proposal(
        case.case_id,
        facts,
        assumptions,
        case.findings,
        case.context["money"],
        actions,
        open_questions=open_questions,
    )
    case.audit.append(
        case.case_id,
        "supervisor",
        "proposal",
        {"actions": [a.__dict__ for a in actions], "assumptions": assumptions},
    )
    case.move(State.PROPOSED, "supervisor", f"{len(actions)} actions proposed")
    case.move(State.AWAITING_APPROVAL, "supervisor", "waiting for human decision")
    return case


def check_approver(
    action_type: str, risk: str, required_role: str, role: str, licence_id: Optional[str]
) -> None:
    if role != required_role:
        raise ApprovalError(f"{action_type} needs role {required_role}, got {role}")
    if risk == "regulated_write" and not licence_id:
        raise ApprovalError("regulated customs action requires a licensed broker licence id")


def run_write(
    tools: MockToolServer,
    action_type: str,
    payload: dict,
    key: str,
    on_timeout: Optional[Callable[[str], None]] = None,
) -> dict:
    """One external write. After a timeout, ask the target whether it was applied before any
    retry; the retry reuses the same key, so the target cannot apply it twice."""
    try:
        return tools.execute(action_type, payload, key)
    except TimeoutError as e:
        if on_timeout:
            on_timeout(str(e))
        status = tools.status(key)
        if status:
            return {"status": "applied_confirmed_after_timeout", "ref": status["ref"]}
        return tools.execute(action_type, payload, key)


def target_matches(tools: Any, key: str, approved_hash: str) -> bool:
    """Verify one write: the target holds the key AND what it stored hashes to the approved
    payload hash. A key that exists with another payload is a mismatch (B8, ADR-038)."""
    found = tools.status(key)
    return found is not None and sha256(canonical(found["payload"])) == approved_hash


def approve(
    case: Case,
    action_index: int,
    approver: str,
    role: str,
    decision: str = "approve",
    licence_id: Optional[str] = None,
    decided_at: Optional[datetime] = None,
) -> Approval:
    if case.state != State.AWAITING_APPROVAL:
        raise ApprovalError(f"case is {case.state.value}, not awaiting approval")
    if decision not in DECISIONS:
        raise ApprovalError(f"decision must be one of {DECISIONS}, got {decision!r}")
    if decided_at is None:
        decided_at = datetime.now(timezone.utc)
    if decided_at.tzinfo is None:
        raise ApprovalError("decided_at must carry a timezone")
    action = case.proposal.actions[action_index]
    check_approver(action.action_type, action.risk, action.required_role, role, licence_id)
    a = Approval(
        action_index,
        approver,
        role,
        decision,
        payload_hash(action.payload),
        licence_id,
        decided_at,
        len(case.approvals) + 1,
    )
    case.approvals.append(a)
    case.audit.append(case.case_id, approver, "approval", a.__dict__)
    return a


def execute(case: Case, tools: MockToolServer) -> Case:
    latest: dict[int, Approval] = {}
    for a in case.approvals:
        if a.decided_at is None:
            raise ApprovalError(f"approval {a.id} of action {a.action_index} has no decided_at")
        if a.decision not in DECISIONS:
            raise ApprovalError(f"approval {a.id} has unknown decision {a.decision!r}")
        cur = latest.get(a.action_index)
        if cur is None or (a.decided_at, a.id) > (cur.decided_at, cur.id):
            latest[a.action_index] = a
    approved = {i: a for i, a in latest.items() if a.decision == "approve"}
    if not approved:
        raise ApprovalError("nothing approved")
    for idx, appr in sorted(approved.items()):
        if payload_hash(case.proposal.actions[idx].payload) != appr.payload_hash:
            raise ApprovalError(f"payload of action {idx} changed after approval")
    case.move(State.EXECUTING, "workflow", f"{len(approved)} approved actions")
    for idx in sorted(approved):
        action = case.proposal.actions[idx]
        key = idempotency_key(case.case_id, action.action_type, action.payload)
        result = run_write(
            tools,
            action.action_type,
            action.payload,
            key,
            lambda err, idx=idx: case.audit.append(
                case.case_id, "workflow", "timeout", {"action": idx, "error": err}
            ),
        )
        case.executions[idx] = {"key": key, **result}
        case.audit.append(
            case.case_id, "workflow", "executed", {"action": idx, **case.executions[idx]}
        )
    case.move(State.VERIFYING, "workflow", "re-reading external state")
    return case


def verify(case: Case, tools: MockToolServer) -> Case:
    ok = all(tools.status(e["key"]) is not None for e in case.executions.values())
    if ok:
        case.move(State.RESOLVED, "workflow", "all actions confirmed in target systems")
    else:
        case.move(State.INVESTIGATING, "workflow", "verification mismatch")
    return case
