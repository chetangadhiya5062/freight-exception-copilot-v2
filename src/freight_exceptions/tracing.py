"""Simple trace log and cost per case (M18.1, ADR-043). Standard library plus our own database.

A trace is a list of spans: name, parent, start, end, duration, status and attributes, for each
workflow step, tool call and model call of one case. Spans are kept in `trace_spans` (migration
0009), not in the hash-chained audit log, because they hold wall times that differ on every run.

Attributes hold only ids, names, counts, durations, token numbers, hashes and labels. They never
hold document text, prompt text, model output or field values: values must be str (at most
MAX_ATTR_CHARS), int, bool or None, and an exception is recorded as its type name only.

Cost per case is the sum over model spans of tokens times a price (`modelio.call_cost_usd`); a
local model costs 0 and the output says so. Deterministic steps have no model cost.

    python -m freight_exceptions.tracing show <case_ref> [--trace TRACE_ID] [--json]
    python -m freight_exceptions.tracing run-golden [--case-ref golden]   # scripted fake model
"""

from __future__ import annotations

import argparse
import json
import re
import time
import uuid
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import sqlalchemy as sa
from sqlalchemy.orm import Session

from .orm import TraceSpanRow

ROOT = Path(__file__).resolve().parents[2]
KINDS = ("run", "step", "tool", "model")
STATUSES = ("ok", "error", "interrupted")
MAX_ATTR_CHARS = 200
GOLDEN_SCENARIO = "scenario_zxou8849202"
GOLDEN_FIXTURES = ROOT / "tests" / "fixtures" / "m14_agent"


def _check_attrs(attrs: dict[str, Any]) -> dict[str, Any]:
    for key, value in attrs.items():
        if not isinstance(value, (str, int, bool, type(None))):
            raise TypeError(f"span attribute {key!r} must be str, int, bool or None")
        if isinstance(value, str) and len(value) > MAX_ATTR_CHARS:
            raise ValueError(f"span attribute {key!r} is longer than {MAX_ATTR_CHARS} characters")
    return dict(attrs)


@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_id: Optional[str]
    case_ref: str
    name: str
    kind: str
    started_at: datetime
    ended_at: Optional[datetime] = None
    duration_us: Optional[int] = None
    status: str = "ok"
    attributes: dict[str, Any] = field(default_factory=dict)

    def set(self, **attrs: Any) -> None:
        self.attributes.update(_check_attrs(attrs))


class Tracer:
    """One trace for one case. One case runs one step at a time, so a stack gives the parent."""

    def __init__(
        self,
        case_ref: str,
        clock: Callable[[], int] = time.perf_counter_ns,
        wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        self.case_ref = case_ref
        self.trace_id = uuid.uuid4().hex
        self.spans: list[Span] = []
        self._stack: list[Span] = []
        self._clock = clock
        self._wall = wall

    @property
    def current(self) -> Optional[Span]:
        return self._stack[-1] if self._stack else None

    @contextmanager
    def span(self, name: str, kind: str, **attrs: Any) -> Iterator[Span]:
        if kind not in KINDS:
            raise ValueError(f"span kind must be one of {KINDS}, got {kind!r}")
        span = Span(
            self.trace_id,
            f"{len(self.spans) + 1:04d}",
            self._stack[-1].span_id if self._stack else None,
            self.case_ref,
            name,
            kind,
            self._wall(),
            attributes=_check_attrs(attrs),
        )
        self.spans.append(span)
        self._stack.append(span)
        began = self._clock()
        try:
            yield span
        except BaseException as e:
            if span.status == "ok":
                span.status = "error"
                span.attributes["error_type"] = type(e).__name__
            raise
        finally:
            span.duration_us = max(0, (self._clock() - began) // 1000)
            span.ended_at = self._wall()
            self._stack.pop()

    def fail(self, exc: BaseException) -> None:
        """Mark the open span as failed. Only the exception's type name is kept: its message can
        carry document or field values."""
        span = self.current
        if span is not None:
            span.status = "error"
            span.attributes["error_type"] = type(exc).__name__


class NullSpan:
    """What `maybe_span` yields without a tracer: takes the same calls and keeps nothing."""

    status = "ok"

    def set(self, **attrs: Any) -> None:
        pass


def maybe_span(
    tracer: Optional[Tracer], name: str, kind: str, **attrs: Any
) -> AbstractContextManager:
    """A real span when there is a tracer, otherwise a null span: behaviour without a tracer is
    exactly the behaviour before tracing existed."""
    return tracer.span(name, kind, **attrs) if tracer is not None else nullcontext(NullSpan())


# ------------------------------------------------------------------ cost


def case_cost(spans: list[Span]) -> dict[str, Any]:
    """Model calls, tokens and cost of one trace. Money is a Decimal string, "n/a" when any call
    has no price. Step and tool spans carry no cost."""
    calls = [s for s in spans if s.kind == "model"]
    total = Decimal(0)
    priced = True
    for s in calls:
        cost = s.attributes.get("cost_usd")
        if cost is None or cost == "n/a":
            priced = False
        else:
            total += Decimal(cost)
    bases = sorted({str(s.attributes.get("cost_basis")) for s in calls})
    return {
        "model_calls": len(calls),
        "tokens_in": sum(int(s.attributes.get("tokens_in") or 0) for s in calls),
        "tokens_out": sum(int(s.attributes.get("tokens_out") or 0) for s in calls),
        "cost_usd": str(total) if priced else "n/a",
        "basis": "; ".join(bases) if bases else "no model calls",
    }


# ------------------------------------------------------------------ storage


class TraceRepository:
    """Callers own the session and the transaction. A trace is saved once, after it is closed."""

    def __init__(self, session: Session):
        self.session = session

    def save(self, spans: list[Span]) -> None:
        if any(s.ended_at is None or s.duration_us is None for s in spans):
            raise ValueError("a span is still open; save a trace after it ends")
        for s in spans:  # insert order = start order, so the identity id keeps the tree order
            self.session.add(
                TraceSpanRow(
                    trace_id=s.trace_id,
                    span_id=s.span_id,
                    parent_id=s.parent_id,
                    case_ref=s.case_ref,
                    name=s.name,
                    kind=s.kind,
                    started_at=s.started_at,
                    ended_at=s.ended_at,
                    duration_us=s.duration_us,
                    status=s.status,
                    attributes=s.attributes,
                )
            )
            self.session.flush()

    def load(self, case_ref: str, trace_id: Optional[str] = None) -> list[Span]:
        """The spans of one trace of the case; the latest trace unless `trace_id` is given."""
        if trace_id is None:
            trace_id = self.session.scalar(
                sa.select(TraceSpanRow.trace_id)
                .where(TraceSpanRow.case_ref == case_ref)
                .order_by(TraceSpanRow.id.desc())
                .limit(1)
            )
        if trace_id is None:
            return []
        rows = self.session.scalars(
            sa.select(TraceSpanRow)
            .where(TraceSpanRow.case_ref == case_ref, TraceSpanRow.trace_id == trace_id)
            .order_by(TraceSpanRow.id)
        )
        return [
            Span(
                r.trace_id,
                r.span_id,
                r.parent_id,
                r.case_ref,
                r.name,
                r.kind,
                r.started_at,
                r.ended_at,
                r.duration_us,
                r.status,
                dict(r.attributes),
            )
            for r in rows
        ]


# ------------------------------------------------------------------ output


def _ms(us: Optional[int]) -> str:
    return "?" if us is None else f"{us // 1000}.{us % 1000:03d} ms"


def render(spans: list[Span]) -> str:
    """The span tree and the cost block. Durations are integers of microseconds, no float."""
    if not spans:
        return "no trace stored for this case"
    children: dict[Optional[str], list[Span]] = {}
    for s in spans:
        children.setdefault(s.parent_id, []).append(s)
    lines = [f"Trace {spans[0].trace_id}  case {spans[0].case_ref}  spans {len(spans)}"]

    def walk(parent: Optional[str], depth: int) -> None:
        for s in children.get(parent, []):
            attrs = " ".join(f"{k}={s.attributes[k]}" for k in sorted(s.attributes))
            lines.append(
                f"{'  ' * depth}{s.name} [{s.kind}] {s.status} {_ms(s.duration_us)}"
                + (f"  {attrs}" if attrs else "")
            )
            walk(s.span_id, depth + 1)

    walk(None, 0)
    c = case_cost(spans)
    lines += [
        "",
        f"Cost: {c['model_calls']} model call(s), tokens in {c['tokens_in']}, "
        f"tokens out {c['tokens_out']}, cost USD {c['cost_usd']} ({c['basis']}).",
        "Deterministic steps and tool calls have no model cost.",
    ]
    return "\n".join(lines)


def to_json(spans: list[Span]) -> str:
    rows = [
        {
            "trace_id": s.trace_id,
            "span_id": s.span_id,
            "parent_id": s.parent_id,
            "case_ref": s.case_ref,
            "name": s.name,
            "kind": s.kind,
            "started_at": s.started_at.isoformat(),
            "ended_at": s.ended_at.isoformat() if s.ended_at else None,
            "duration_us": s.duration_us,
            "status": s.status,
            "attributes": s.attributes,
        }
        for s in spans
    ]
    return json.dumps({"spans": rows, "cost": case_cost(spans)}, indent=2, sort_keys=True)


# ------------------------------------------------------------------ the golden case


def scripted_answer(request: Any) -> str:
    """The scripted fake model of the golden run: every offered fact id and one fixed hypothesis
    (the shape of the M14 tests' `pick_all`)."""
    ids = re.findall(r"^(F\d+):", request.prompt_text, re.M)
    return json.dumps(
        {
            "fact_ids": ids,
            "hypotheses": [
                {
                    "text": "The yard queue may have slowed the pickup",
                    "would_check": "the terminal gate queue report",
                }
            ],
        }
    )


def run_golden(
    session: Session,
    case_ref: str = "golden",
    fixtures: Path = GOLDEN_FIXTURES,
    data_dir: Path = ROOT / "data",
) -> str:
    """Run the golden case through the agent with the scripted fake model, resume it, save its
    trace and return the trace id. No network, no model."""
    from .agent import Agent  # agent.py imports this module
    from .mcp_servers import terminal_server, tms_server
    from .modelio import FakeBackend
    from .repositories import RateRepository

    agent = Agent(
        RateRepository(session).table(),
        data_dir / "tariff_tree_subset.json",
        tms_server(fixtures),
        terminal_server(fixtures),
        FakeBackend(nav_fn=scripted_answer),
    )
    run = agent.start(data_dir / GOLDEN_SCENARIO, case_id=case_ref)
    if run.status != "awaiting_human":
        raise RuntimeError(f"golden case ended {run.status}, not awaiting_human")
    agent.resume(case_ref, "golden-run-decision")
    TraceRepository(session).save(run.trace.spans)
    return run.trace.trace_id


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Read a case's trace and cost")
    sub = ap.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="print one stored trace and its cost")
    show.add_argument("case_ref")
    show.add_argument("--trace", default=None, help="trace id (default: the latest of the case)")
    show.add_argument("--json", action="store_true")
    golden = sub.add_parser("run-golden", help="run the golden case with the scripted fake model")
    golden.add_argument("--case-ref", default="golden")
    return ap.parse_args(argv)


def execute(session: Session, args: argparse.Namespace) -> tuple[str, bool]:
    """(text to print, whether a trace was found). `run-golden` prints what `show` prints."""
    if args.command == "run-golden":
        case_ref, trace_id, as_json = args.case_ref, run_golden(session, args.case_ref), False
    else:
        case_ref, trace_id, as_json = args.case_ref, args.trace, args.json
    spans = TraceRepository(session).load(case_ref, trace_id)
    return (to_json(spans) if as_json else render(spans)), bool(spans)


def main(argv: Optional[list[str]] = None) -> int:
    from .settings import DbSettings

    args = parse_args(argv)
    engine = sa.create_engine(DbSettings.from_env().sqlalchemy_url)
    try:
        with Session(engine) as session:
            text, found = execute(session, args)
            session.commit()
    finally:
        engine.dispose()
    print(text)
    return 0 if found else 1


if __name__ == "__main__":
    raise SystemExit(main())
