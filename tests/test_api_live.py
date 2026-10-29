"""M16.2: GET /cases/{ref}/status and the SSE stream GET /cases/{ref}/events (ADR-041), plus the
break-it test for the same action decided twice. Real Postgres (committed rows), no network.

Starlette's TestClient returns a response only when the app has finished it, so every stream here
ends on its own: on a finished state, or at the lifetime, which the tests make short."""

import itertools
import json
import threading

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from freight_exceptions.api import create_app, get_session
from freight_exceptions.case_events import FINISHED_STATES, EventTiming
from freight_exceptions.repositories import RateRepository
from freight_exceptions.workflow import MockToolServer, State

SCENARIO = "scenario_zxou8849202"
LICENCE = "BRK-TEST-0001"
_refs = itertools.count(1)
FAST = EventTiming(poll_s=0.05, heartbeat_s=0.2, lifetime_s=0.6, retry_ms=3000)


@pytest.fixture
def ref(race_engine, data_dir):
    with Session(race_engine) as s:
        if not s.scalar(sa.text("select count(*) from rates")):
            RateRepository(s).import_json(data_dir / "rates.json")
            s.commit()
    return f"LIVE-{next(_refs):04d}"


def make_client(race_engine, data_dir, timing=FAST):
    app = create_app(data_dir=data_dir, tools=MockToolServer(), events=timing)
    app.state.engine = race_engine  # the lifespan does not run without `with TestClient`

    def real_session():
        with Session(race_engine) as s:
            yield s

    app.dependency_overrides[get_session] = real_session
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def client(race_engine, data_dir, ref):
    c = make_client(race_engine, data_dir)
    assert c.post("/cases", json={"case_ref": ref, "scenario": SCENARIO}).status_code == 201
    return c


def body(client, ref, i, **over):
    a = client.get(f"/cases/{ref}/proposal").json()["actions"][i]
    b = {
        "action_index": i,
        "approver": "demo-user",
        "role": a["required_role"],
        "decision": "approve",
        "payload_hash": a["payload_hash"],
    }
    if a["required_role"] == "licensed_broker":
        b["licence_id"] = LICENCE
    return {**b, **over}


def approve(client, ref, i, **over):
    return client.post(f"/cases/{ref}/approvals", json=body(client, ref, i, **over))


def execute(client, ref, i, key):
    h = client.get(f"/cases/{ref}/proposal").json()["actions"][i]["payload_hash"]
    return client.post(
        f"/cases/{ref}/executions",
        json={"action_index": i, "payload_hash": h},
        headers={"Idempotency-Key": key},
    )


def sql(engine, text, **params):
    with engine.begin() as c:
        return c.execute(sa.text(text), params)


def count(engine, text, **params):
    with engine.connect() as c:
        return c.scalar(sa.text(text), params)


def parse(text):
    """-> list of (event, data) for events, ('comment', text) for comments, ('retry', ms)."""
    out = []
    for block in text.split("\n\n"):
        block = block.strip("\n")
        if not block:
            continue
        event, data = "message", None
        for line in block.split("\n"):
            if line.startswith(":"):
                out.append(("comment", line[1:].strip()))
            elif line.startswith("retry:"):
                out.append(("retry", line.split(":", 1)[1].strip()))
            elif line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = json.loads(line.split(":", 1)[1])
        if data is not None:
            out.append((event, data))
    return out


def stream(client, ref):
    with client.stream("GET", f"/cases/{ref}/events") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        return parse("".join(r.iter_text()))


def cases_in(events):
    return [d for e, d in events if e == "case"]


# ------------------------------------------------------------------ finished states


def test_finished_states_are_derived_from_the_state_machine():
    assert FINISHED_STATES == {State.RESOLVED}  # a new terminal state must show up here


# ------------------------------------------------------------------ /status


def test_status_before_and_after_a_decision(client, ref):
    s = client.get(f"/cases/{ref}/status").json()
    assert s["case_ref"] == ref and s["state"] == "AWAITING_APPROVAL" and s["finished"] is False
    assert [a["index"] for a in s["actions"]] == [0, 1, 2, 3]
    assert all(
        a == {**a, "decision": None, "approver": None, "execution_status": None}
        for a in s["actions"]
    )
    assert approve(client, ref, 0).status_code == 201
    a0 = client.get(f"/cases/{ref}/status").json()["actions"][0]
    assert a0 == {
        "index": 0,
        "decision": "approve",
        "approver": "demo-user",
        "execution_status": None,
    }
    assert execute(client, ref, 0, f"{ref}-k1").status_code == 201
    s = client.get(f"/cases/{ref}/status").json()
    assert s["state"] == "EXECUTING"
    assert s["actions"][0]["execution_status"] == "applied"


def test_status_unknown_case_404(client):
    r = client.get("/cases/NOPE/status")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_events_unknown_case_404(client):
    r = client.get("/cases/NOPE/events")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_reject_end_to_end(client, ref, race_engine):
    for i in range(4):
        assert approve(client, ref, i, decision="reject").status_code == 201
    s = client.get(f"/cases/{ref}/status").json()
    assert s["state"] == "INVESTIGATING" and s["finished"] is False
    assert [a["decision"] for a in s["actions"]] == ["reject"] * 4
    assert [a["execution_status"] for a in s["actions"]] == [None] * 4
    r = execute(client, ref, 0, f"{ref}-k1")
    # the case already left AWAITING_APPROVAL, so the state check answers first
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_state"
    assert (
        count(
            race_engine,
            "select count(*) from executions e join approvals a on a.id = e.approval_id "
            "join proposals p on p.id = a.proposal_id join cases c on c.id = p.case_id "
            "where c.case_ref = :r",
            r=ref,
        )
        == 0
    )


def test_a_resolved_case_is_finished(client, ref):
    for i in range(4):
        assert approve(client, ref, i).status_code == 201
        assert execute(client, ref, i, f"{ref}-k{i}").status_code == 201
    s = client.get(f"/cases/{ref}/status").json()
    assert s["state"] == "RESOLVED" and s["finished"] is True


# ------------------------------------------------------------------ SSE


def test_stream_first_event_is_the_snapshot_and_retry_is_sent_once(client, ref):
    ev = stream(client, ref)
    assert ev[0] == ("retry", "3000")
    assert [e for e, _ in ev].count("retry") == 1
    first = cases_in(ev)[0]
    assert first == client.get(f"/cases/{ref}/status").json()


def test_stream_sends_only_changes(client, ref):
    ev = stream(client, ref)  # nothing changes during 0.6 s
    assert len(cases_in(ev)) == 1


def test_stream_sends_a_change(client, ref, race_engine):
    t = threading.Timer(
        0.25,
        sql,
        args=(race_engine, "update cases set state = 'ESCALATED' where case_ref = :r"),
        kwargs={"r": ref},
    )
    t.start()
    ev = stream(client, ref)
    t.join()
    states = [c["state"] for c in cases_in(ev)]
    assert states == ["AWAITING_APPROVAL", "ESCALATED"]


def test_stream_sends_heartbeats(client, ref):
    assert ("comment", "heartbeat") in stream(client, ref)


def test_stream_on_a_resolved_case_sends_one_snapshot_then_end(client, ref):
    sql(client.app.state.engine, "update cases set state = 'RESOLVED' where case_ref = :r", r=ref)
    ev = stream(client, ref)
    assert [e for e, _ in ev if e != "retry"] == ["case", "end"]
    assert cases_in(ev)[0]["finished"] is True


def test_stream_on_a_rejected_case_closes_at_the_lifetime_without_end(client, ref):
    for i in range(4):
        approve(client, ref, i, decision="reject")
    ev = stream(client, ref)
    assert cases_in(ev)[0]["state"] == "INVESTIGATING"
    assert "end" not in [e for e, _ in ev]


def test_stream_on_an_escalated_case_closes_at_the_lifetime_without_end(client, ref):
    sql(client.app.state.engine, "update cases set state = 'ESCALATED' where case_ref = :r", r=ref)
    ev = stream(client, ref)
    assert cases_in(ev)[0]["state"] == "ESCALATED" and cases_in(ev)[0]["finished"] is False
    assert "end" not in [e for e, _ in ev]


def test_an_open_stream_holds_no_database_connection(race_engine, data_dir, ref):
    """After the first event the stream waits between polls with nothing checked out."""
    c = make_client(race_engine, data_dir, EventTiming(0.05, 10.0, 1.0, 3000))
    c.post("/cases", json={"case_ref": ref, "scenario": SCENARIO})
    samples = []
    stop = threading.Event()

    def sample():
        threading.Event().wait(0.4)  # the first event is long sent by now
        while not stop.is_set():
            samples.append(race_engine.pool.checkedout())
            threading.Event().wait(0.002)

    t = threading.Thread(target=sample)
    t.start()
    ev = stream(c, ref)
    stop.set()
    t.join()
    assert len(cases_in(ev)) == 1 and len(samples) > 20
    assert 0 in samples  # a poll's own read is short; a held connection would never show 0


def test_the_lifetime_ends_a_stream(race_engine, data_dir, ref):
    c = make_client(race_engine, data_dir, EventTiming(0.05, 10.0, 0.3, 3000))
    c.post("/cases", json={"case_ref": ref, "scenario": SCENARIO})
    assert len(cases_in(stream(c, ref))) == 1  # returned, so the stream did end


# ------------------------------------------------------------------ break it: two tabs


def test_same_action_approved_twice_gives_one_approval(client, ref, race_engine):
    first = approve(client, ref, 0)
    second = approve(client, ref, 0)
    assert (first.status_code, second.status_code) == (201, 409)
    assert second.json()["error"]["code"] == "conflict"
    assert (
        count(
            race_engine,
            "select count(*) from approvals a join proposals p on p.id = a.proposal_id "
            "join cases c on c.id = p.case_id where c.case_ref = :r",
            r=ref,
        )
        == 1
    )
    s = client.get(f"/cases/{ref}/status").json()
    assert s["actions"][0]["decision"] == "approve"


def test_same_action_executed_twice_with_two_keys_gives_one_execution(client, ref, race_engine):
    assert approve(client, ref, 0).status_code == 201
    first = execute(client, ref, 0, f"{ref}-tab1")
    second = execute(client, ref, 0, f"{ref}-tab2")  # the other tab, a new key (page reloaded)
    assert (first.status_code, second.status_code) == (201, 409)
    assert second.json()["error"]["code"] == "already_executed"
    assert (
        count(
            race_engine,
            "select count(*) from executions e join approvals a on a.id = e.approval_id "
            "join proposals p on p.id = a.proposal_id join cases c on c.id = p.case_id "
            "where c.case_ref = :r",
            r=ref,
        )
        == 1
    )


def test_same_key_twice_is_a_replay(client, ref):
    assert approve(client, ref, 0).status_code == 201
    first = execute(client, ref, 0, f"{ref}-tab3")
    again = execute(client, ref, 0, f"{ref}-tab3")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.headers["idempotent-replayed"] == "true"
    assert again.json() == first.json()
