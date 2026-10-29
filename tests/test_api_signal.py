"""M15.1: POST /cases/{ref}/approvals tells the case workflow after the commit (ADR-037).
A fake signaller stands in for Temporal here; the real one is used in test_case_workflow.py."""

import itertools

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from temporalio.service import RPCError, RPCStatusCode

from freight_exceptions.api import create_app, get_session
from freight_exceptions.repositories import RateRepository
from freight_exceptions.workflow import MockToolServer

SCENARIO = "scenario_zxou8849202"
_refs = itertools.count(1)


@pytest.fixture
def ref(race_engine, data_dir):
    with Session(race_engine) as s:
        if not s.scalar(sa.text("select count(*) from rates")):
            RateRepository(s).import_json(data_dir / "rates.json")
            s.commit()
    return f"SIG-{next(_refs):04d}"


def make_client(race_engine, data_dir, signaller):
    app = create_app(data_dir=data_dir, tools=MockToolServer(), signaller=signaller)

    def real_session():
        with Session(race_engine) as s:
            yield s

    app.dependency_overrides[get_session] = real_session
    return TestClient(app, raise_server_exceptions=False)


def first_body(client, ref):
    a = client.get(f"/cases/{ref}/proposal").json()["actions"][0]
    body = {
        "action_index": 0,
        "approver": "x",
        "role": a["required_role"],
        "decision": "approve",
        "payload_hash": a["payload_hash"],
    }
    if a["required_role"] == "licensed_broker":
        body["licence_id"] = "BRK-TEST-0001"
    return body


def count(engine, sql, **params):
    with engine.connect() as c:
        return c.scalar(sa.text(sql), params)


def test_signal_is_sent_after_the_commit(race_engine, data_dir, ref):
    seen = []

    def signaller(case_ref):
        # a second connection sees the approval only if it was committed
        seen.append(
            (
                case_ref,
                count(
                    race_engine,
                    "select count(*) from approvals a join proposals p on p.id = a.proposal_id "
                    "join cases c on c.id = p.case_id where c.case_ref = :r",
                    r=case_ref,
                ),
            )
        )

    client = make_client(race_engine, data_dir, signaller)
    assert client.post("/cases", json={"case_ref": ref, "scenario": SCENARIO}).status_code == 201
    assert seen == []  # creating a case signals nothing
    assert client.post(f"/cases/{ref}/approvals", json=first_body(client, ref)).status_code == 201
    assert seen == [(ref, 1)]


def test_no_signal_for_a_refused_approval(race_engine, data_dir, ref):
    seen = []
    client = make_client(race_engine, data_dir, seen.append)
    client.post("/cases", json={"case_ref": ref, "scenario": SCENARIO})
    body = {**first_body(client, ref), "payload_hash": "0" * 64}
    assert client.post(f"/cases/{ref}/approvals", json=body).status_code == 409
    assert seen == []


def test_a_failed_signal_keeps_the_approval_and_is_audited(race_engine, data_dir, ref, caplog):
    def broken(case_ref):
        raise ConnectionError("temporal is down")

    client = make_client(race_engine, data_dir, broken)
    client.post("/cases", json={"case_ref": ref, "scenario": SCENARIO})
    with caplog.at_level("WARNING"):
        r = client.post(f"/cases/{ref}/approvals", json=first_body(client, ref))
    assert r.status_code == 201
    where = "c.case_ref = :r"
    assert (
        count(
            race_engine,
            "select count(*) from approvals a join proposals p on p.id = a.proposal_id "
            f"join cases c on c.id = p.case_id where {where}",
            r=ref,
        )
        == 1
    )
    data = count(
        race_engine,
        "select a.data->>'error' from audit_events a join cases c on c.id = a.case_id "
        f"where {where} and a.event = 'approval_signal_failed'",
        r=ref,
    )
    assert data == "ConnectionError"
    assert "approval signal" in caplog.text and "ConnectionError" in caplog.text
    assert reasons(race_engine, ref) == ["signal_failed"]


def reasons(engine, ref):
    with engine.connect() as c:
        return list(
            c.scalars(
                sa.text(
                    "select a.data->>'reason' from audit_events a join cases c on c.id = a.case_id "
                    "where c.case_ref = :r and a.event = 'approval_signal_failed' order by a.seq"
                ),
                {"r": ref},
            )
        )


def test_case_without_a_workflow_is_approved_and_audited_once(race_engine, data_dir, ref):
    """Every POST /cases case has no Temporal workflow: the signal finds nothing (M16.2)."""

    def no_workflow(case_ref):
        raise RPCError("workflow not found", RPCStatusCode.NOT_FOUND, b"")

    client = make_client(race_engine, data_dir, no_workflow)
    client.post("/cases", json={"case_ref": ref, "scenario": SCENARIO})
    r = client.post(f"/cases/{ref}/approvals", json=first_body(client, ref))
    assert r.status_code == 201
    assert reasons(race_engine, ref) == ["workflow_not_found"]
    err = count(
        race_engine,
        "select a.data->>'error' from audit_events a join cases c on c.id = a.case_id "
        "where c.case_ref = :r and a.event = 'approval_signal_failed'",
        r=ref,
    )
    assert err == "RPCError"  # the type name only, never the server's text (rule 7)


def test_default_signaller_follows_the_environment():
    from freight_exceptions.approval_signal import TemporalSignaller, default_signaller

    assert default_signaller({}) is None
    assert default_signaller({"TEMPORAL_ADDRESS": ""}) is None
    s = default_signaller({"TEMPORAL_ADDRESS": "127.0.0.1:7233"})
    assert isinstance(s, TemporalSignaller) and s.address == "127.0.0.1:7233"


def test_without_a_signaller_nothing_is_sent_or_audited(race_engine, data_dir, ref):
    client = make_client(race_engine, data_dir, None)
    client.post("/cases", json={"case_ref": ref, "scenario": SCENARIO})
    assert client.post(f"/cases/{ref}/approvals", json=first_body(client, ref)).status_code == 201
    assert (
        count(
            race_engine,
            "select count(*) from audit_events a join cases c on c.id = a.case_id "
            "where c.case_ref = :r and a.event = 'approval_signal_failed'",
            r=ref,
        )
        == 0
    )
