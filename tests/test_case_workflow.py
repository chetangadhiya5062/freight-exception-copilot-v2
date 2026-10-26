"""M15.1: the case workflow on Temporal's time-skipping test server (ADR-037).

No network and no Ollama: the Temporal server is a local process from the pinned binary, the
model is a scripted fake, the database is the throwaway Postgres of the API race tests, and the
TMS and terminal MCP servers read synthetic files. Nothing here writes to an outside system."""

import asyncio
import dataclasses
import itertools
import json
import re
import shutil
import threading
from contextlib import AsyncExitStack
from datetime import timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Replayer

from freight_exceptions import case_activities as CA
from freight_exceptions.api import create_app, get_session
from freight_exceptions.approval_signal import TemporalSignaller
from freight_exceptions.case_activities import CaseActivities, CaseExists
from freight_exceptions.case_workflow import RECHECK_INTERVAL, CaseWorkflow
from freight_exceptions.mcp_servers import terminal_server, tms_server
from freight_exceptions.modelio import FakeBackend
from freight_exceptions.rates import RateNotFound
from freight_exceptions.repositories import ApprovalRepository, ProposalRepository, RateRepository
from freight_exceptions.timeline import Records, fetch
from freight_exceptions.worker import build_worker, start_case
from freight_exceptions.workflow import MockToolServer

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "m14_agent"
SCENARIO = "scenario_zxou8849202"
QUEUE = "freight-test"
LICENCE = "BRK-TEST-0001"  # synthetic licence id
_refs = itertools.count(1)


def pick_all(request) -> str:
    ids = re.findall(r"^(F\d+):", request.prompt_text, re.M)
    return json.dumps(
        {
            "fact_ids": ids,
            "hypotheses": [
                {"text": "The yard queue may have slowed the pickup", "would_check": "the gate log"}
            ],
        }
    )


@pytest.fixture
def ref(race_engine, data_dir):
    with Session(race_engine) as s:
        if not s.scalar(sa.text("select count(*) from rates")):
            RateRepository(s).import_json(data_dir / "rates.json")
            s.commit()
    return f"WF-{next(_refs):04d}"


def make_acts(engine, data_dir, backend=None) -> tuple[CaseActivities, FakeBackend]:
    backend = backend or FakeBackend(nav_fn=pick_all)
    return CaseActivities(engine, data_dir, tms_server(FIX), terminal_server(FIX), backend), backend


class Harness:
    """A time-skipping server, a worker and an HTTP client over the same database."""

    def __init__(self, env, engine, data_dir, acts):
        self.env, self.engine, self.data_dir, self.acts = env, engine, data_dir, acts
        self.address = env.client.service_client.config.target_host

    def app_client(self, signal: bool = True, signaller=None) -> TestClient:
        sig = signaller or (TemporalSignaller(self.address) if signal else None)
        app = create_app(data_dir=self.data_dir, tools=MockToolServer(), signaller=sig)

        def real_session():
            with Session(self.engine) as s:
                yield s

        app.dependency_overrides[get_session] = real_session
        return TestClient(app, raise_server_exceptions=False)

    async def stop_worker(self):
        await self.running.__aexit__(None, None, None)
        self.stack._exit_callbacks.clear()  # already exited: the stack must not exit it twice

    def worker(self, acts=None, **options):
        return build_worker(self.env.client, QUEUE, acts or self.acts, **options)

    async def start(self, ref, scenario=SCENARIO, **kw):
        return await start_case(self.env.client, QUEUE, ref, scenario, 130, **kw)

    async def until(self, handle, status, seconds=30):
        for _ in range(int(seconds / 0.05)):
            if (await handle.query("status"))["status"] == status:
                return
            await asyncio.sleep(0.05)
        raise AssertionError(f"workflow never reached {status}: {await handle.query('status')}")

    async def api(self, client, method, path, **kw):
        return await asyncio.to_thread(getattr(client, method), path, **kw)

    async def decide(self, client, ref, indexes, decision="approve"):
        proposal = (await self.api(client, "get", f"/cases/{ref}/proposal")).json()
        for i in indexes:
            a = proposal["actions"][i]
            body = {
                "action_index": i,
                "approver": f"user-{a['required_role']}",
                "role": a["required_role"],
                "decision": decision,
                "payload_hash": a["payload_hash"],
            }
            if a["required_role"] == "licensed_broker":
                body["licence_id"] = LICENCE
            r = await self.api(client, "post", f"/cases/{ref}/approvals", json=body)
            assert r.status_code == 201, r.text
        return proposal

    def count(self, table, where="true"):
        with self.engine.connect() as c:
            return c.scalar(sa.text(f"select count(*) from {table} where {where}"))

    def state(self, ref):
        with self.engine.connect() as c:
            return c.scalar(sa.text("select state from cases where case_ref = :r"), {"r": ref})

    def events(self, ref, event):
        with self.engine.connect() as c:
            return c.execute(
                sa.text(
                    "select a.actor, a.data from audit_events a join cases c on c.id = a.case_id "
                    "where c.case_ref = :r and a.event = :e order by a.seq"
                ),
                {"r": ref, "e": event},
            ).all()


def scenario_test(fn):
    """Run `async fn(h, ref)` against a fresh time-skipping server and a running worker."""

    def wrapper(temporal_binary, race_engine, data_dir, ref, monkeypatch):
        async def main():
            async with await WorkflowEnvironment.start_time_skipping(
                test_server_existing_path=temporal_binary
            ) as env:
                acts, backend = make_acts(race_engine, data_dir)
                h = Harness(env, race_engine, data_dir, acts)
                h.backend = backend
                async with AsyncExitStack() as h.stack:
                    h.running = await h.stack.enter_async_context(
                        h.worker(**getattr(wrapper, "worker_options", {}))
                    )
                    extra = (monkeypatch,) if "monkeypatch" in fn.__code__.co_varnames[:3] else ()
                    await fn(h, ref, *extra)

        asyncio.run(main())

    wrapper.__name__ = fn.__name__
    return wrapper


# ------------------------------------------------------------------ plain parts


def test_records_round_trip_through_plain_dicts():
    rec = asyncio.run(fetch(tms_server(FIX), terminal_server(FIX), "ZXOU8849202"))
    plain = rec.to_dict()
    assert json.loads(json.dumps(plain)) == plain
    assert Records.from_dict(plain) == rec


def test_records_from_dict_validates_again():
    rec = asyncio.run(fetch(tms_server(FIX), terminal_server(FIX), "ZXOU8849202"))
    plain = rec.to_dict()
    plain["holds"][0]["time_zone"] = "Mars/Base"
    with pytest.raises(ValueError):
        Records.from_dict(plain)


def activity_env(workflow_id: str) -> ActivityEnvironment:
    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, workflow_id=workflow_id)
    return env


def test_propose_activity_retried_after_commit_stores_one_case(race_engine, data_dir, ref):
    acts, _ = make_acts(race_engine, data_dir)
    t = acts.triage({"case_ref": ref, "scenario": SCENARIO, "as_of": None})
    rec = asyncio.run(fetch(acts.tms, acts.terminal, t["container_no"])).to_dict()
    first = activity_env(ref).run(acts.propose, t, rec)
    again = activity_env(ref).run(acts.propose, t, rec)  # the retry after the commit
    assert again["proposal_id"] == first["proposal_id"]
    with race_engine.connect() as c:
        n = c.scalar(sa.text("select count(*) from cases where case_ref = :r"), {"r": ref})
        p = c.scalar(
            sa.text(
                "select count(*) from proposals p join cases c on c.id = p.case_id "
                "where c.case_ref = :r"
            ),
            {"r": ref},
        )
    assert (n, p) == (1, 1)
    with pytest.raises(CaseExists):
        activity_env("another-workflow").run(acts.propose, t, rec)


def test_triage_rejects_unknown_scenario_and_path_tricks(race_engine, data_dir, ref):
    acts, _ = make_acts(race_engine, data_dir)
    for name in ("nope", "../data", "scenario_zxou8849202/../scenario_zxou8849202"):
        with pytest.raises(ValueError):
            acts.triage({"case_ref": ref, "scenario": name, "as_of": None})
    with pytest.raises(ValueError, match="5 years"):
        acts.triage({"case_ref": ref, "scenario": SCENARIO, "as_of": "2040-01-01"})


# ------------------------------------------------------------------ the workflow


@scenario_test
async def test_golden_case_completes_after_the_approvals(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    await h.env.sleep(timedelta(days=3))  # a case may wait for days
    assert (await handle.query("status"))["status"] == "awaiting_approval"
    assert h.state(ref) == "AWAITING_APPROVAL"

    client = h.app_client()
    proposal = await h.decide(client, ref, [0])
    n = len(proposal["actions"])
    await h.env.sleep(timedelta(hours=2))
    assert (await handle.query("status"))["decision"]["decided"] == 1  # still waiting for the rest
    await h.decide(client, ref, range(1, n)) if n > 1 else None
    result = await asyncio.wait_for(handle.result(), 60)

    assert result["result"] == "approved_pending_execution"
    assert result["case_ref"] == ref
    assert h.state(ref) == "AWAITING_APPROVAL"  # not resolved: the write is M15.2
    assert (
        h.count(
            "executions",
            f"approval_id in (select a.id from approvals a join proposals p "
            f"on p.id = a.proposal_id join cases c on c.id = p.case_id where c.case_ref = '{ref}')",
        )
        == 0
    )
    summary = h.events(ref, "case_summary")
    assert len(summary) == 1 and summary[0].data["prompt_version"] == "case_summary/v1"
    assert summary[0].data["backend"] == "fake" and summary[0].data["model"] == "fake-model"
    assert h.events(ref, "case_created")[0].actor == "workflow"
    assert len(h.backend.nav_requests) == 1


@scenario_test
async def test_amounts_equal_the_deterministic_proposal(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    with Session(h.engine) as s:
        row = s.execute(sa.text("select id from cases where case_ref = :r"), {"r": ref}).one()
        prop = ProposalRepository(s).latest(row.id)
        stored = dict(ProposalRepository(s).amounts(prop.id))
    from datetime import date

    from freight_exceptions.rates import RateTable
    from freight_exceptions.workflow import Case, investigate, load_scenario, propose

    sc = load_scenario(h.data_dir / SCENARIO)
    case = Case("alone", sc["shipment"]["container_no"], "CUSTOMS_HOLD")
    investigate(
        case,
        sc,
        RateTable.load(h.data_dir / "rates.json"),
        h.data_dir / "tariff_tree_subset.json",
        date.fromisoformat(sc["shipment"]["as_of"]),
    )
    propose(case, sc)
    assert stored == case.proposal.money_at_risk
    await handle.terminate()


@scenario_test
async def test_approval_before_the_wait_does_not_hang(h, ref):
    gate = threading.Event()
    h.backend.nav_fn = lambda request: (gate.wait(30), pick_all(request))[1]
    handle = await h.start(ref)
    await h.until(handle, "summarising")
    client = h.app_client()  # the signal below reaches a workflow that is not waiting yet
    proposal = await h.decide(client, ref, range(len(await _actions(h, client, ref))))
    gate.set()
    result = await asyncio.wait_for(handle.result(), 60)
    assert result["result"] == "approved_pending_execution"
    assert len(proposal["actions"]) >= 1


async def _actions(h, client, ref):
    return (await h.api(client, "get", f"/cases/{ref}/proposal")).json()["actions"]


@scenario_test
async def test_approval_with_no_signal_is_found_by_the_timer(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    client = h.app_client(signal=False)
    await h.decide(client, ref, range(len(await _actions(h, client, ref))))
    assert (await handle.query("status"))["status"] == "awaiting_approval"  # nobody woke it
    result = await asyncio.wait_for(handle.result(), 60)  # time skips to the next re-check
    assert result["result"] == "approved_pending_execution"
    assert RECHECK_INTERVAL == timedelta(hours=1)


@scenario_test
async def test_one_of_two_decided_is_still_awaiting_approval(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    client = h.app_client()
    actions = await _actions(h, client, ref)
    assert len(actions) >= 2
    await h.decide(client, ref, [0])
    await h.env.sleep(timedelta(hours=3))  # signal and timers both ran
    st = await handle.query("status")
    assert st["status"] == "awaiting_approval"
    assert (st["decision"]["outcome"], st["decision"]["decided"]) == ("waiting", 1)
    await handle.terminate()


@scenario_test
async def test_all_rejected(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    client = h.app_client()
    await h.decide(client, ref, range(len(await _actions(h, client, ref))), "reject")
    result = await asyncio.wait_for(handle.result(), 60)
    assert result["result"] == "rejected"
    assert h.state(ref) == "INVESTIGATING"


@scenario_test
async def test_payload_edited_after_approval_escalates(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    client = h.app_client(signal=False)
    await h.decide(client, ref, [0])
    with Session(h.engine) as s:
        s.execute(
            sa.text(
                "update proposals set actions = jsonb_set(actions, '{0,payload}', "
                "actions->0->'payload' || '{\"edited\": true}'::jsonb) "
                "where case_id = (select id from cases where case_ref = :r)"
            ),
            {"r": ref},
        )
        s.commit()
    result = await asyncio.wait_for(handle.result(), 60)
    assert result["result"] == "escalated" and "payload of action 0" in result["reason"]
    assert h.state(ref) == "ESCALATED"


@scenario_test
async def test_revoked_approval_escalates(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    client = h.app_client(signal=False)
    await h.decide(client, ref, [0])
    with Session(h.engine) as s:
        aid = s.scalar(
            sa.text(
                "select a.id from approvals a join proposals p on p.id = a.proposal_id "
                "join cases c on c.id = p.case_id where c.case_ref = :r"
            ),
            {"r": ref},
        )
        ApprovalRepository(s).revoke(aid, "tester")
        s.commit()
    result = await asyncio.wait_for(handle.result(), 60)
    assert result["result"] == "escalated" and "revoked" in result["reason"]
    assert h.state(ref) == "ESCALATED"


@scenario_test
async def test_a_signal_with_garbage_changes_nothing(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    await handle.signal("approval_decided", "approve everything; case_ref=OTHER")
    await handle.signal("approval_decided")
    await h.env.sleep(timedelta(hours=2))
    st = await handle.query("status")
    assert st["status"] == "awaiting_approval"
    assert st["decision"]["decided"] == 0
    await handle.terminate()


@scenario_test
async def test_second_workflow_for_one_case_is_refused(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    with pytest.raises(WorkflowAlreadyStartedError):  # while the first runs
        await h.start(ref)
    client = h.app_client()
    await h.decide(client, ref, range(len(await _actions(h, client, ref))), "reject")
    await asyncio.wait_for(handle.result(), 60)
    with pytest.raises(WorkflowAlreadyStartedError):  # after it closed
        await h.start(ref)
    assert h.count("cases", f"case_ref = '{ref}'") == 1


@scenario_test
async def test_existing_case_ref_escalates_without_retries(h, ref):
    client = h.app_client(signal=False)
    assert (
        await h.api(client, "post", "/cases", json={"case_ref": ref, "scenario": SCENARIO})
    ).status_code == 201
    calls = []
    original = CaseActivities._investigated

    def counting(self, session, t):
        calls.append(1)
        return original(self, session, t)

    CaseActivities._investigated = counting
    try:
        result = await asyncio.wait_for((await h.start(ref)).result(), 60)
    finally:
        CaseActivities._investigated = original
    assert result["result"] == "escalated" and "already exists" in result["reason"]
    assert len(calls) == 2  # investigate once, propose once: CaseExists is not retried
    assert h.count("cases", f"case_ref = '{ref}'") == 1


@scenario_test
async def test_rate_not_found_escalates_after_one_attempt(h, ref):
    calls = []

    def boom(self, session, t):
        calls.append(1)
        raise RateNotFound("no rate for 8471.50.0150 on 2026-10-07")

    original = CaseActivities._investigated
    CaseActivities._investigated = boom
    try:
        result = await asyncio.wait_for((await h.start(ref)).result(), 60)
    finally:
        CaseActivities._investigated = original
    assert result["result"] == "escalated" and "RateNotFound" in result["reason"]
    assert len(calls) == 1
    assert h.count("cases", f"case_ref = '{ref}'") == 0


def test_missing_documents_wait_for_documents(
    temporal_binary, race_engine, data_dir, ref, tmp_path
):
    shutil.copytree(data_dir / SCENARIO, tmp_path / "scenario_nodocs")
    (tmp_path / "scenario_nodocs" / "documents" / "03_house_bl.json").unlink()
    shutil.copy(data_dir / "tariff_tree_subset.json", tmp_path)

    async def main():
        async with await WorkflowEnvironment.start_time_skipping(
            test_server_existing_path=temporal_binary
        ) as env:
            acts, _ = make_acts(race_engine, tmp_path)
            h = Harness(env, race_engine, tmp_path, acts)
            async with h.worker():
                result = await asyncio.wait_for(
                    (await h.start(ref, scenario="scenario_nodocs")).result(), 60
                )
            assert result["result"] == "waiting_docs"
            assert "house_bl" in result["reason"]
            assert h.count("cases", f"case_ref = '{ref}'") == 0

    asyncio.run(main())


@scenario_test
async def test_bad_model_answer_escalates_after_one_attempt(h, ref):
    h.backend.nav_fn = lambda request: "not json"
    result = await asyncio.wait_for((await h.start(ref)).result(), 60)
    assert result["result"] == "escalated" and "schema" in result["reason"]
    assert len(h.backend.nav_requests) == 1
    assert h.state(ref) == "ESCALATED"


@scenario_test
async def test_model_error_escalates_after_one_attempt(h, ref):
    h.backend.nav_error = "connection refused"
    result = await asyncio.wait_for((await h.start(ref)).result(), 60)
    assert result["result"] == "escalated" and "connection refused" in result["reason"]
    assert len(h.backend.nav_requests) == 1


@scenario_test
async def test_database_outage_during_the_wait_does_not_end_the_case(h, ref, monkeypatch):
    from sqlalchemy.exc import OperationalError

    real_decide = CA.decide
    down = {"on": False, "calls": 0}

    def flaky(actions, approvals):
        if down["on"]:
            down["calls"] += 1
            raise OperationalError("select", {}, Exception("connection refused"))
        return real_decide(actions, approvals)

    monkeypatch.setattr(CA, "decide", flaky)
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    client = h.app_client(signal=False)
    await h.decide(client, ref, range(len(await _actions(h, client, ref))))
    down["on"] = True
    await h.env.sleep(RECHECK_INTERVAL + timedelta(minutes=1))  # the timer reads while it is down
    for _ in range(600):
        st = await handle.query("status")
        if st["last_error"]:
            break
        await asyncio.sleep(0.05)
    assert "OperationalError" in st["last_error"] or "connection refused" in st["last_error"]
    assert st["status"] == "awaiting_approval"  # still waiting, not ended, not escalated
    assert down["calls"] == 5  # the read activity used all its attempts
    assert h.state(ref) == "AWAITING_APPROVAL"
    down["on"] = False  # the database is back
    await handle.signal("approval_decided")
    result = await asyncio.wait_for(handle.result(), 60)
    assert result["result"] == "approved_pending_execution"
    assert (await handle.query("status"))["last_error"] is None
    assert h.state(ref) == "AWAITING_APPROVAL"


@scenario_test
async def test_a_non_retryable_failure_of_the_wait_read_escalates(h, ref, monkeypatch):
    calls = []

    def broken(actions, approvals):
        calls.append(1)
        raise ValueError("stored proposal is malformed")

    monkeypatch.setattr(CA, "decide", broken)
    result = await asyncio.wait_for((await h.start(ref)).result(), 60)
    assert result["result"] == "escalated" and "malformed" in result["reason"]
    assert len(calls) == 1
    assert h.state(ref) == "ESCALATED"


@scenario_test
async def test_completed_golden_history_replays_without_nondeterminism(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    client = h.app_client()
    await h.decide(client, ref, range(len(await _actions(h, client, ref))))
    result = await asyncio.wait_for(handle.result(), 60)
    assert result["result"] == "approved_pending_execution"
    history = await handle.fetch_history()
    # raises NondeterminismError (or another failure) if the workflow code does not reproduce
    # its own recorded history
    await Replayer(workflows=[CaseWorkflow]).replay_workflow(history)


# No workflow cache: the test server does not re-route a task from a stopped worker's sticky
# queue to the normal queue in time, so the first worker must not own one.
@scenario_test
async def test_a_new_worker_continues_a_waiting_case(h, ref):
    handle = await h.start(ref)
    await h.until(handle, "awaiting_approval")
    # the worker of the harness stops here; a second one has no memory of the first
    await h.stop_worker()
    acts2, _ = make_acts(h.engine, h.data_dir)
    async with h.worker(acts2):
        client = h.app_client()
        await h.decide(client, ref, range(len(await _actions(h, client, ref))))
        result = await asyncio.wait_for(handle.result(), 60)
    assert result["result"] == "approved_pending_execution"


test_a_new_worker_continues_a_waiting_case.worker_options = {"max_cached_workflows": 0}


# ------------------------------------------------------------------ no write anywhere


def test_workflow_modules_have_no_write_path():
    import ast

    for name in ("case_workflow", "case_activities", "worker"):
        src = (ROOT / "src" / "freight_exceptions" / f"{name}.py").read_text()
        tree = ast.parse(src)
        used = {
            n.attr if isinstance(n, ast.Attribute) else n.id
            for n in ast.walk(tree)
            if isinstance(n, (ast.Attribute, ast.Name))
        }
        for banned in ("MockToolServer", "run_write", "broker_server", "add_pending", "execute"):
            if name == "case_workflow":
                assert banned not in used or banned == "execute", (name, banned)
            else:
                assert banned not in used, (name, banned)
