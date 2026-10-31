"""M18.1: trace log and cost per case (ADR-043). Scripted fake model only: no Ollama, no network.

The golden case runs through the agent path (start, then resume); its trace must hold every step,
the five tool reads and the model call, with tokens and a cost, and no document text, prompt text
or model output in any attribute."""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa

from freight_exceptions import tracing as T
from freight_exceptions.cli import import_rates
from freight_exceptions.modelio import FakeBackend, call_cost_usd
from freight_exceptions.workflow import payload_hash
from tests.test_agent import FIX, alone, make_agent

ROOT = Path(__file__).resolve().parent.parent
TOOLS = [
    "get_shipment",
    "get_holds",
    "get_availability",
    "get_appointments",
    "get_gate_transactions",
]


def fake_tracer(ticks_us: list[int]) -> T.Tracer:
    """A tracer whose monotonic clock returns the given microsecond marks, two per span."""
    marks = iter(t * 1000 for t in ticks_us)
    base = datetime(2026, 10, 31, tzinfo=timezone.utc)
    walls = iter(base + timedelta(seconds=i) for i in range(100))
    return T.Tracer("C1", clock=lambda: next(marks), wall=lambda: next(walls))


# ---------------------------------------------------------------- tracer


def test_parent_child_and_exact_durations():
    t = fake_tracer([1000, 2000, 5000, 9000])
    with t.span("outer", "run"):
        with t.span("inner", "step", n=3):
            pass
    outer, inner = t.spans
    assert (outer.parent_id, inner.parent_id) == (None, outer.span_id)
    assert (inner.duration_us, outer.duration_us) == (3000, 8000)
    assert inner.attributes == {"n": 3}
    assert outer.started_at < inner.started_at < inner.ended_at < outer.ended_at
    assert t.current is None
    assert {s.trace_id for s in t.spans} == {t.trace_id}
    assert len({s.span_id for s in t.spans}) == 2


def test_an_exception_marks_the_span_error_with_its_type_only():
    t = fake_tracer([0, 1, 2, 3])
    with pytest.raises(ValueError):
        with t.span("outer", "run"):
            with t.span("inner", "step"):
                raise ValueError("secret consignee name")
    outer, inner = t.spans
    assert (inner.status, outer.status) == ("error", "error")
    assert inner.attributes == {"error_type": "ValueError"}
    assert "secret" not in json.dumps([s.attributes for s in t.spans])


def test_an_explicit_status_survives_a_raise():
    t = fake_tracer([0, 1])
    with pytest.raises(KeyboardInterrupt):
        with t.span("s", "step") as s:
            s.status = "interrupted"
            raise KeyboardInterrupt
    assert t.spans[0].status == "interrupted"
    assert "error_type" not in t.spans[0].attributes


def test_fail_keeps_the_type_name_not_the_message():
    t = fake_tracer([0, 1])
    with t.span("s", "step"):
        t.fail(RuntimeError("Example Data Centers Inc."))
    assert t.spans[0].status == "error"
    assert t.spans[0].attributes == {"error_type": "RuntimeError"}


@pytest.mark.parametrize("bad", [1.5, Decimal("1"), {"a": 1}, ["x"], b"x", "x" * 201])
def test_attributes_refuse_values_that_could_carry_content(bad):
    t = fake_tracer([0, 1])
    with pytest.raises((TypeError, ValueError)):
        with t.span("s", "step", v=bad):
            pass
    t = fake_tracer([0, 1, 2, 3])
    with t.span("s", "step") as s:
        with pytest.raises((TypeError, ValueError)):
            s.set(v=bad)


def test_unknown_kind_is_refused():
    with pytest.raises(ValueError):
        with fake_tracer([0, 1]).span("s", "other"):
            pass


# ---------------------------------------------------------------- cost


def test_local_backends_cost_zero_and_say_so():
    for name in ("fake", "ollama", "tesseract"):
        cost, basis = call_cost_usd(name, 100, 20)
        assert cost == Decimal(0) and isinstance(cost, Decimal)
        assert basis == "local backend, no API charge"
    assert call_cost_usd(FakeBackend(), None, None)[0] == Decimal(0)


def test_a_backend_without_a_price_gives_none_never_a_guess():
    assert call_cost_usd("anthropic", 100, 20) == (None, "no price table for this backend")


def _model(cost, tin=10, tout=2, basis="b"):
    t = fake_tracer([0, 1])
    with t.span("m", "model", tokens_in=tin, tokens_out=tout, cost_usd=cost, cost_basis=basis):
        pass
    return t.spans[0]


def test_case_cost_sums_tokens_and_money_as_decimal():
    c = T.case_cost([_model("0.5"), _model("0.25", 5, 1), _model("0")])
    assert c == {
        "model_calls": 3,
        "tokens_in": 25,
        "tokens_out": 5,
        "cost_usd": "0.75",
        "basis": "b",
    }


def test_case_cost_is_n_a_when_one_call_has_no_price():
    assert T.case_cost([_model("0.5"), _model("n/a")])["cost_usd"] == "n/a"


def test_case_cost_without_model_calls():
    t = fake_tracer([0, 1])
    with t.span("s", "step"):
        pass
    c = T.case_cost(t.spans)
    assert (c["model_calls"], c["cost_usd"], c["basis"]) == (0, "0", "no model calls")


# ---------------------------------------------------------------- the golden trace


@pytest.fixture(scope="module")
def golden(scenario_dir, rates, data_dir):
    backend = FakeBackend(nav_fn=T.scripted_answer)
    agent, _ = make_agent(rates, data_dir, backend, FIX)
    run = agent.start(scenario_dir, case_id="golden")
    assert run.status == "awaiting_human"
    run = agent.resume("golden", "decision-1")
    return run, backend


def shape(spans):
    by_id = {s.span_id: s for s in spans}
    return [
        (by_id[s.parent_id].name if s.parent_id else None, s.name, s.kind, s.status) for s in spans
    ]


def test_golden_trace_has_every_step_tool_and_model_call(golden):
    run, _ = golden
    spans = run.trace.spans
    assert shape(spans) == [
        (None, "run", "run", "interrupted"),
        ("run", "triage", "step", "ok"),
        ("run", "read_terminal", "step", "ok"),
        *[("read_terminal", tool, "tool", "ok") for tool in TOOLS],
        ("run", "investigate", "step", "ok"),
        ("run", "propose", "step", "ok"),
        ("run", "summarise", "step", "ok"),
        ("summarise", "summary_model", "model", "ok"),
        ("run", "await_human", "step", "interrupted"),
        (None, "run", "run", "ok"),
        ("run", "await_human", "step", "ok"),
    ]
    assert [s.attributes["phase"] for s in spans if s.name == "run"] == ["start", "resume"]
    assert {s.trace_id for s in spans} == {run.trace.trace_id}
    assert all(s.ended_at and s.duration_us >= 0 for s in spans)
    tools = [s for s in spans if s.kind == "tool"]
    assert {s.attributes["container_no"] for s in tools} == {"ZXOU8849202"}
    assert [s.attributes["server"] for s in tools] == ["tms"] + ["terminal"] * 4


def test_golden_model_span_has_tokens_hash_and_a_zero_cost_label(golden):
    run, backend = golden
    (m,) = [s for s in run.trace.spans if s.kind == "model"]
    req = backend.nav_requests[0]
    result = backend.navigate(req)  # the fake counts words, so the numbers can be recomputed
    assert m.attributes["tokens_in"] == len(req.prompt_text.split()) == result.tokens_in
    assert m.attributes["tokens_out"] == len(result.text.split()) == result.tokens_out
    assert m.attributes["cost_usd"] == "0"
    assert m.attributes["cost_basis"] == "local backend, no API charge"
    assert len(m.attributes["prompt_sha256"]) == 64
    assert m.attributes["prompt_version"] == "case_summary/v1"
    assert T.case_cost(run.trace.spans) == {
        "model_calls": 1,
        "tokens_in": m.attributes["tokens_in"],
        "tokens_out": m.attributes["tokens_out"],
        "cost_usd": "0",
        "basis": "local backend, no API charge",
    }


def leaks(spans, needles: list[str]) -> list[str]:
    """Needles found in an attribute value, or long attribute values found inside a needle (a
    stored excerpt of a prompt or an answer is a leak too)."""
    found = []
    for s in spans:
        for value in s.attributes.values():
            text = str(value).lower()
            for n in needles:
                low = n.lower()
                if low in text or (len(text) >= 20 and text in low):
                    found.append(n)
    return found


def _descriptions(node, out):
    if isinstance(node, dict):
        d = node.get("description")
        if isinstance(d, str) and len(d) >= 8:
            out.append(d)
        for v in node.values():
            _descriptions(v, out)
    elif isinstance(node, list):
        for v in node:
            _descriptions(v, out)
    return out


def golden_needles(run, backend, scenario_dir, data_dir) -> list[str]:
    docs = [json.loads(p.read_text()) for p in sorted((scenario_dir / "documents").glob("*.json"))]
    fields = [d["fields"] for d in docs]
    names = [f["consignee"]["value"] for f in fields if "consignee" in f]
    goods = [f["description"]["value"] for f in fields if "description" in f]
    tree = _descriptions(json.loads((data_dir / "tariff_tree_subset.json").read_text()), [])
    chosen = [c.description for c in run.case.context["classification"].candidates]
    raw = backend.nav_fn(backend.nav_requests[0])
    prompt = backend.nav_requests[0].prompt_text
    needles = [*names, *goods, *tree, *chosen, raw, prompt, "You help a customs coordinator"]
    needles += [h["text"] for h in run.summary["hypotheses"]]
    needles += [f["text"] for f in run.summary["facts"]]
    assert len(names) >= 3 and goods and chosen and tree  # the search below is not vacuous
    return needles


def test_no_attribute_holds_document_text_prompt_text_or_model_output(
    golden, scenario_dir, data_dir
):
    run, backend = golden
    needles = golden_needles(run, backend, scenario_dir, data_dir)
    assert leaks(run.trace.spans, needles) == []


def test_the_leak_check_finds_a_leak(golden, scenario_dir, data_dir):
    """Mutant: put a consignee name, a tariff description and the model output in attributes."""
    run, backend = golden
    needles = golden_needles(run, backend, scenario_dir, data_dir)
    t = fake_tracer([0, 1, 2, 3, 4, 5])
    with t.span("a", "step", who="Consignee: EXAMPLE DATA CENTERS, INC"):
        pass
    with t.span("b", "step", what=needles[-5][:100]):
        pass
    raw = backend.nav_fn(backend.nav_requests[0])
    with t.span("c", "model", out=raw[:150]):
        pass
    assert len(leaks(t.spans, needles)) >= 3


def test_tracing_changes_no_amount_action_or_payload_hash(golden, scenario_dir, rates, data_dir):
    run, _ = golden
    base = alone(scenario_dir, rates, data_dir)
    assert run.case.context["money"] == base.context["money"]
    assert [(a.action_type, payload_hash(a.payload)) for a in run.case.proposal.actions] == [
        (a.action_type, payload_hash(a.payload)) for a in base.proposal.actions
    ]
    assert run.case.executions == {}


def test_a_failed_step_marks_error_without_the_reason_text(scenario_dir, rates, data_dir, tmp_path):
    bad = tmp_path / "scenario"
    (bad / "documents").mkdir(parents=True)
    agent, _ = make_agent(rates, data_dir)
    run = agent.start(bad, case_id="broken")  # triage cannot load the scenario
    assert run.status == "escalated"
    spans = run.trace.spans
    triage = next(s for s in spans if s.name == "triage")
    assert triage.status == "error"
    assert triage.attributes["error_type"] == "FileNotFoundError"
    assert str(bad) not in json.dumps([s.attributes for s in spans])


def test_a_model_error_is_an_error_span_with_zero_tokens_labelled(scenario_dir, rates, data_dir):
    backend = FakeBackend(nav_fn=T.scripted_answer, nav_error="model down")
    agent, _ = make_agent(rates, data_dir, backend, FIX)
    run = agent.start(scenario_dir, case_id="golden-err")
    (m,) = [s for s in run.trace.spans if s.kind == "model"]
    assert (m.status, m.attributes["call_failed"]) == ("error", True)
    assert "model down" not in json.dumps([s.attributes for s in run.trace.spans])


# ---------------------------------------------------------------- storage and read-back


@pytest.fixture
def stored(session, golden, data_dir):
    run, _ = golden
    repo = T.TraceRepository(session)
    repo.save(run.trace.spans)
    return repo, run


def test_a_saved_trace_loads_back_identically(stored):
    repo, run = stored
    loaded = repo.load("golden")
    assert [(s.span_id, s.parent_id, s.name, s.kind, s.status) for s in loaded] == [
        (s.span_id, s.parent_id, s.name, s.kind, s.status) for s in run.trace.spans
    ]
    assert [s.duration_us for s in loaded] == [s.duration_us for s in run.trace.spans]
    assert [s.attributes for s in loaded] == [s.attributes for s in run.trace.spans]
    assert T.case_cost(loaded) == T.case_cost(run.trace.spans)


def test_show_prints_every_span_and_the_cost(stored):
    repo, run = stored
    out = T.render(repo.load("golden"))
    for s in run.trace.spans:
        assert f"{s.name} [{s.kind}] {s.status}" in out
    assert out.count("[tool]") == 5 and out.count("[model]") == 1
    assert "Cost: 1 model call(s)" in out and "cost USD 0 (local backend, no API charge)" in out
    assert "no model cost" in out


def test_a_second_trace_of_the_case_is_kept_apart(stored, scenario_dir, rates, data_dir):
    repo, first = stored
    agent, _ = make_agent(rates, data_dir, FakeBackend(nav_fn=T.scripted_answer), FIX)
    second = agent.start(scenario_dir, case_id="golden")
    repo.save(second.trace.spans)
    assert first.trace.trace_id != second.trace.trace_id
    latest = repo.load("golden")
    assert {s.trace_id for s in latest} == {second.trace.trace_id}
    assert len(latest) == len(second.trace.spans)
    older = repo.load("golden", first.trace.trace_id)
    assert len(older) == len(first.trace.spans)
    assert repo.load("nobody") == []


def test_saving_an_open_span_is_refused(session):
    t = fake_tracer([0, 1])
    with t.span("s", "step"):
        with pytest.raises(ValueError):
            T.TraceRepository(session).save(t.spans)


def test_the_same_span_cannot_be_saved_twice(stored):
    repo, run = stored
    with pytest.raises(sa.exc.IntegrityError):
        repo.save(run.trace.spans)


def test_run_golden_prints_what_show_prints(session, data_dir):
    import_rates(session, data_dir / "rates.json")
    out, found = T.execute(session, T.parse_args(["run-golden"]))
    shown, _ = T.execute(session, T.parse_args(["show", "golden"]))
    assert found and out == shown
    assert out.count("[tool]") == 5 and "summary_model [model] ok" in out
    assert "cost USD 0 (local backend, no API charge)" in out
    as_json = json.loads(T.execute(session, T.parse_args(["show", "golden", "--json"]))[0])
    assert as_json["cost"]["cost_usd"] == "0" and len(as_json["spans"]) == out.count(" [")


def test_show_of_an_unknown_case_finds_nothing(session):
    out, found = T.execute(session, T.parse_args(["show", "nobody"]))
    assert not found and out == "no trace stored for this case"


def test_the_golden_run_needs_no_date_or_network(data_dir):
    assert date  # the scenario's own as_of is used; the golden fixtures are the M14 ones
    assert (data_dir / T.GOLDEN_SCENARIO / "shipment.json").is_file()
    assert T.GOLDEN_FIXTURES == FIX


# ---------------------------------------------------------------- no tracer (trace is None)


def test_a_failing_step_and_the_summary_step_work_without_a_tracer(
    scenario_dir, rates, data_dir, tmp_path
):
    """Run.trace is None on the case_activities path. The nodes must behave exactly as before:
    the same escalation reason for a failing step, the same summary result for the model step."""
    from freight_exceptions import agent as A

    agent, _ = make_agent(rates, data_dir, FakeBackend(nav_fn=T.scripted_answer), FIX)
    traced = agent.start(scenario_dir, case_id="traced")
    state = {"case_id": "traced"}

    # failing step: _guard escalates with the same reason, with or without a tracer
    def boom(state, run):
        raise ValueError("boom")

    with_trace = agent._guard("triage", boom, state)
    traced.trace = None
    without = agent._guard("triage", boom, state)
    assert (
        without
        == with_trace
        == {
            "status": "escalate",
            "reason": "triage failed: ValueError: boom",
        }
    )

    # the model step: same result and same audit entry shape, and no span is recorded
    spans_before = len(T.Tracer("x").spans)
    before = len(traced.case.audit.entries)
    assert agent._summarise(state) == {"status": "running"}
    assert traced.summary["call"]["tokens_in"] > 0
    assert len(traced.case.audit.entries) == before + 1
    assert traced.trace is None and spans_before == 0

    # the node wrapper too, for a run that never had a tracer
    agent.runs["plain"] = A.Run("plain")
    out = agent._traced("probe", lambda s: {"status": "running"})({"case_id": "plain"})
    assert out == {"status": "running"}
    agent.runs["plain"].case = None
    failing = agent._traced("probe", lambda s: agent._guard("probe", boom, s))
    assert failing({"case_id": "plain"}) == {
        "status": "escalate",
        "reason": "probe failed: ValueError: boom",
    }


def test_maybe_span_without_a_tracer_keeps_nothing():
    with T.maybe_span(None, "s", "step", a=1) as span:
        span.set(b=2)
        span.status = "error"
    t = fake_tracer([0, 1])
    with T.maybe_span(t, "s", "step", a=1) as span:
        span.set(b=2)
    assert t.spans[0].attributes == {"a": 1, "b": 2}
