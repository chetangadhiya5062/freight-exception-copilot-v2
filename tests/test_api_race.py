"""Two real sessions on Postgres: a competing row is committed between the API's check and its
insert, so the unique constraint fires inside flush(). The client must get a 409 ErrorOut, never
a 500, and nothing may be written twice. Runs on its own throwaway database (conftest.race_engine);
every test uses a fresh case_ref."""

import itertools

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from freight_exceptions.api import create_app, get_session
from freight_exceptions.orm import ApprovalRow
from freight_exceptions.repositories import (
    ApprovalRepository,
    CaseRepository,
    ExecutionRepository,
    RateRepository,
)
from freight_exceptions.workflow import MockToolServer

SCENARIO = "scenario_zxou8849202"
LICENCE = "BRK-TEST-0001"  # synthetic licence id
_refs = itertools.count(1)


@pytest.fixture
def ref(race_engine, data_dir):
    with Session(race_engine) as s:
        if not s.scalar(sa.text("select count(*) from rates")):
            RateRepository(s).import_json(data_dir / "rates.json")
            s.commit()
    return f"RACE-{next(_refs):04d}"


@pytest.fixture
def tools():
    return MockToolServer()


@pytest.fixture
def client(race_engine, data_dir, tools):
    app = create_app(data_dir=data_dir, tools=tools)

    def real_session():
        with Session(race_engine) as s:
            yield s

    app.dependency_overrides[get_session] = real_session
    return TestClient(app, raise_server_exceptions=False)


def _race_once(monkeypatch, cls, name, rival):
    """After the first call of cls.name returns None, `rival(other_session)` commits a competing
    row from another session, so the API's own insert then hits the constraint."""
    original = getattr(cls, name)
    fired = []

    def wrapper(self, *args, **kwargs):
        found = original(self, *args, **kwargs)
        if found is None and not fired:
            fired.append(True)
            with Session(self.session.get_bind()) as other:
                rival(other)
                other.commit()
        return found

    monkeypatch.setattr(cls, name, wrapper)
    return fired


def _error(resp, status, code):
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    return body["error"]


def _count(engine, table, where="true"):
    with engine.connect() as c:
        return c.scalar(sa.text(f"select count(*) from {table} where {where}"))


def _approve_body(client, ref, i):
    a = client.get(f"/cases/{ref}/proposal").json()["actions"][i]
    body = {
        "action_index": i,
        "approver": f"user-{a['required_role']}",
        "role": a["required_role"],
        "decision": "approve",
        "payload_hash": a["payload_hash"],
    }
    if a["required_role"] == "licensed_broker":
        body["licence_id"] = LICENCE
    return body


def test_two_posts_with_one_case_ref_give_409(client, race_engine, monkeypatch, ref):
    fired = _race_once(
        monkeypatch, CaseRepository, "get", lambda other: CaseRepository(other).add(ref, "OPEN")
    )
    r = client.post("/cases", json={"case_ref": ref, "scenario": SCENARIO})
    _error(r, 409, "conflict")
    assert fired
    assert _count(race_engine, "cases", f"case_ref = '{ref}'") == 1


def test_two_approvals_for_one_action_give_409(client, race_engine, monkeypatch, ref):
    assert client.post("/cases", json={"case_ref": ref, "scenario": SCENARIO}).status_code == 201
    body = _approve_body(client, ref, 0)
    audit_before = _count(race_engine, "audit_events")

    def rival(other):
        prop_id = other.scalar(
            sa.text(
                "select p.id from proposals p join cases c on c.id = p.case_id "
                f"where c.case_ref = '{ref}'"
            )
        )
        ApprovalRepository(other).add(
            prop_id,
            0,
            approver="rival",
            role=body["role"],
            decision="approve",
            payload_hash=body["payload_hash"],
            licence_id=body.get("licence_id"),
        )

    fired = _race_once(monkeypatch, ApprovalRepository, "get", rival)
    _error(client.post(f"/cases/{ref}/approvals", json=body), 409, "conflict")
    assert fired
    assert (
        _count(
            race_engine,
            "approvals a join proposals p on p.id = a.proposal_id "
            f"join cases c on c.id = p.case_id and c.case_ref = '{ref}'",
        )
        == 1
    )
    assert _count(race_engine, "audit_events") == audit_before


def test_two_executions_of_one_approval_give_409_and_one_write(
    client, race_engine, tools, monkeypatch, ref
):
    assert client.post("/cases", json={"case_ref": ref, "scenario": SCENARIO}).status_code == 201
    body = _approve_body(client, ref, 0)
    assert client.post(f"/cases/{ref}/approvals", json=body).status_code == 201

    def rival(other):
        appr = other.get(
            ApprovalRow,
            other.scalar(
                sa.text(
                    "select a.id from approvals a join proposals p on p.id = a.proposal_id "
                    f"join cases c on c.id = p.case_id where c.case_ref = '{ref}' "
                    "and a.action_index = 0"
                )
            ),
        )
        ExecutionRepository(other).add_pending(
            appr.id, "request_bl_correction", "carrier", f"key-rival-{ref}", appr.payload_hash
        )

    fired = _race_once(monkeypatch, ExecutionRepository, "for_approval", rival)
    r = client.post(
        f"/cases/{ref}/executions",
        json={"action_index": 0, "payload_hash": body["payload_hash"]},
        headers={"Idempotency-Key": f"key-mine-{ref}"},
    )
    _error(r, 409, "conflict")
    assert fired
    assert tools.calls == []  # the loser never reached the external write
    assert _count(race_engine, "executions", "idempotency_key like '%" + ref + "'") == 1
    state = _count(race_engine, "cases", f"case_ref = '{ref}' and state = 'AWAITING_APPROVAL'")
    assert state == 1  # the loser's state change was rolled back
