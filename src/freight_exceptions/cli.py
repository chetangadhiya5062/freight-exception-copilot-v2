"""Command line entry point.

    python -m freight_exceptions.cli data/scenario_zxou8849202
    python -m freight_exceptions.cli data/scenario_zxou8849202 --demo-approve --out out
    python -m freight_exceptions.cli --import-rates   # data/rates.json -> rates table (POSTGRES_*)

Writes a Markdown case report and a hash-chained audit log (JSON lines).
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from .audit import canonical
from .orm import RateRow
from .rates import RateTable
from .repositories import RateRepository
from .settings import DbSettings
from .workflow import (
    Case,
    MockToolServer,
    State,
    approve,
    execute,
    investigate,
    load_scenario,
    propose,
    verify,
)

ROOT = Path(__file__).resolve().parents[2]


def render(case: Case) -> str:
    p = case.proposal
    L = [
        f"# Case {case.case_id} - {case.container_no}",
        "",
        f"**State:** {case.state.value}  ",
        f"**Exception:** {case.exception_type}",
        "",
    ]
    if case.state == State.WAITING_DOCS:
        return "\n".join(L + [f"Waiting for documents: {case.context['missing_docs']}"])
    if case.state == State.ESCALATED and not p:
        return "\n".join(L + [f"Escalated: {case.context.get('rate_error')}"])
    L += ["## Findings (facts with evidence)", ""]
    for f in case.findings:
        L.append(f"- **[{f.severity}] {f.rule_id}** - {f.message}: `{f.values}`")
        L.append(f"  - evidence: {', '.join(f.evidence)}")
        if f.hypothesis:
            L.append(f"  - hypothesis (to confirm): {f.hypothesis}")
    sr = case.context["classification"]
    L += ["", "## Classification - BM25 retrieval with legal-note check (ADR-028)", ""]
    for i, c in enumerate(sr.candidates, 1):
        L.append(f"{i}. **{c.code}** - {c.description[:100]} (score {c.score:.2f})")
        for code, why in c.path:
            L.append(f"   - {code}: {why}")
    L.append("")
    L.append("Rejected by legal-note constraints:")
    for code, why in sr.rejected:
        L.append(f"- {code}: {why}")
    m = case.context["money"]
    dem = case.context["demurrage"]
    L += ["", "## Money (deterministic, Decimal)", "", "| Item | USD |", "| --- | --- |"]
    for k, v in m.items():
        L.append(f"| {k} | {v} |")
    L += [
        "",
        f"Last free day: **{dem.last_free_day}**; chargeable days so far: {dem.chargeable_days}; "
        "each further day costs "
        + (f"USD {dem.next_day_rate}." if dem.next_day_rate is not None else "no contract rate."),
        "",
    ]
    dd = case.context["dd_check"]
    L += [
        "## D&D invoice check (FMC billing rule)",
        "",
        f"Invoice {dd.invoice_id}: billed USD {dd.billed_total}, recomputed USD {dd.recomputed_total}; "
        f"enforceable as issued: {dd.enforceable}; dispute by {dd.dispute_by or 'unknown'}",
        "",
    ]
    L += [f"- {d}" for d in dd.defects]
    L += ["", "## Assumptions (not facts)", ""] + [f"- {a}" for a in p.assumptions]
    L += [
        "",
        "## Proposed actions (need human approval)",
        "",
        "| # | Action | System | Risk | Approver role |",
        "| --- | --- | --- | --- | --- |",
    ]
    for i, a in enumerate(p.actions):
        L.append(f"| {i} | {a.action_type} | {a.target_system} | {a.risk} | {a.required_role} |")
    L += ["", "## Open questions", ""] + [f"- {q}" for q in p.open_questions]
    if case.executions:
        L += ["", "## Execution", ""]
        for i, e in case.executions.items():
            L.append(f"- action {i}: {e['status']} ref={e['ref']} key={e['key']}")
    ok, bad = case.audit.verify()
    L += ["", f"Audit chain: {len(case.audit.entries)} entries, intact={ok}"]
    return "\n".join(L)


def import_rates(session: Session, path: Path) -> int:
    """Load rates.json into an empty rates table; returns rows written (0 if already loaded)."""
    if session.scalar(sa.select(sa.func.count()).select_from(RateRow)):
        return 0
    return RateRepository(session).import_json(path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the freight exception vertical slice")
    ap.add_argument("scenario", nargs="?", default=str(ROOT / "data" / "scenario_zxou8849202"))
    ap.add_argument("--as-of", default=None, help="evaluation date (YYYY-MM-DD)")
    ap.add_argument(
        "--demo-approve",
        action="store_true",
        help="simulate human approvals + execution with an injected timeout",
    )
    ap.add_argument("--out", default="out")
    ap.add_argument(
        "--import-rates",
        action="store_true",
        help="load data/rates.json into the Postgres rates table and exit",
    )
    args = ap.parse_args(argv)

    if args.import_rates:
        engine = sa.create_engine(DbSettings.from_env().sqlalchemy_url)
        with Session(engine) as session:
            n = import_rates(session, ROOT / "data" / "rates.json")
            session.commit()
        engine.dispose()
        print(f"imported {n} rate rows" if n else "rates table already loaded; nothing imported")
        return 0

    sc = load_scenario(args.scenario)
    as_of = date.fromisoformat(args.as_of or sc["shipment"]["as_of"])
    rates = RateTable.load(ROOT / "data" / "rates.json")
    case = Case(
        case_id="CASE-0001",
        container_no=sc["shipment"]["container_no"],
        exception_type="CUSTOMS_HOLD",
    )
    case.audit.append(case.case_id, "intake", "events", sc["events"])
    investigate(case, sc, rates, ROOT / "data" / "tariff_tree_subset.json", as_of)
    if case.state == State.INVESTIGATING:
        propose(case, sc)

    if args.demo_approve and case.state == State.AWAITING_APPROVAL:
        for i, a in enumerate(case.proposal.actions):
            lic = "BRK-DEMO-0001" if a.required_role == "licensed_broker" else None
            approve(case, i, f"demo-{a.required_role}", a.required_role, licence_id=lic)
        tools = MockToolServer(timeout_after_apply={"send_dd_dispute"})
        execute(case, tools)
        verify(case, tools)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = render(case)
    (out / f"{case.case_id}_report.md").write_text(report, encoding="utf-8")
    (out / f"{case.case_id}_audit.jsonl").write_text(
        "\n".join(canonical(e) for e in case.audit.entries) + "\n", encoding="utf-8"
    )
    print(report)
    print(f"\nWrote {out / (case.case_id + '_report.md')} and audit log.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
