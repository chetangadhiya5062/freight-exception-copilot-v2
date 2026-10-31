"""Gate 3, third part (M18.1): a proposal in under 5 minutes for synthetic cases.

What is timed: `Agent.start()` from the call until the case waits for a human with a proposal:
triage, the five MCP reads, BM25 classification with the legal-note check, settlement, the
delay-cause analysis, the proposal and the summary. Data generation and fixtures are outside the
timer. Cases: the five M14 demo cases (the golden scenario and synthetic bundles 1, 3, 4 and 5 of
seed 42). The summary model is the scripted fake model, so model latency is 0: the 5-minute limit
is shown for the pipeline without model latency. No network, no GPU."""

import time
from decimal import ROUND_HALF_UP, Decimal

import pytest

from freight_exceptions.modelio import FakeBackend
from freight_exceptions.synth import generate
from freight_exceptions.tracing import scripted_answer
from freight_exceptions.workflow import State
from tests.test_agent import DEMO, FIX, demo_dir, make_agent

LIMIT_S = Decimal(300)  # docs/plan.md Gate 3: a proposal ready in under 5 minutes
PROPERTY = "proposal_seconds"


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    d = tmp_path_factory.mktemp("synth") / "v1"
    generate(d, seed=42, count=200)
    return d


@pytest.mark.parametrize("name", list(DEMO))
def test_a_proposal_is_ready_in_under_five_minutes(
    name, bundles, scenario_dir, rates, data_dir, record_property
):
    agent, _ = make_agent(rates, data_dir, FakeBackend(nav_fn=scripted_answer), FIX)
    folder = demo_dir(name, bundles, scenario_dir)
    began = time.perf_counter()
    run = agent.start(folder, case_id=name)
    seconds = Decimal(str(time.perf_counter() - began)).quantize(Decimal("0.001"), ROUND_HALF_UP)

    assert run.status == "awaiting_human"
    assert run.case.state is State.AWAITING_APPROVAL and run.case.proposal.actions
    record_property(PROPERTY, f"{name}:{seconds}")
    assert seconds < LIMIT_S
