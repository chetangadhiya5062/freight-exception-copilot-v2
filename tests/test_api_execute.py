"""Proposal, approval and execution endpoints on the rolled-back Postgres session."""

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from freight_exceptions.api import create_app, get_session
from freight_exceptions.audit import canonical, sha256
from freight_exceptions.orm import ApprovalRow, AuditEventRow, CaseRow, ExecutionRow
from freight_exceptions.repositories import AuditRepository, RateRepository
from freight_exceptions.workflow import MockToolServer, idempotency_key

BODY = {"case_ref": "CASE-0001", "scenario": "scenario_zxou8849202"}
LICENCE = "BRK-TEST-0001"  # synthetic licence id
ACTIONS = [
    "request_bl_correction",
    "correct_entry_classification",
    "send_dd_dispute",
    "update_erp_status",
]


def _make(session, data_dir, tools) -> TestClient:
    app = create_app(data_dir=data_dir, tools=tools)
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


@pytest.fixture
def tools():
    return MockToolServer()


@pytest.fixture
def client(session, data_dir, tools):
    RateRepository(session).import_json(data_dir / "rates.json")
    c = _make(session, data_dir, tools)
    assert c.post("/cases", json=BODY).status_code == 201
    return c


def _assert_error(resp, status: int, code: str) -> dict:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body["error"]


def _proposal(client) -> dict:
    r = client.get("/cases/CASE-0001/proposal")
    assert r.status_code == 200
    return r.json()


def _approval(client, i: int, **over) -> dict:
    a = _proposal(client)["actions"][i]
    body = {
        "action_index": i,
        "approver": f"user-{a['required_role']}",
        "role": a["required_role"],
        "decision": "approve",
        "payload_hash": a["payload_hash"],
    }
    if a["required_role"] == "licensed_broker":
        body["licence_id"] = LICENCE
    return {**body, **over}


def _approve(client, i: int, **over):
    return client.post("/cases/CASE-0001/approvals", json=_approval(client, i, **over))


def _execute(client, i: int, key: str, **over):
    body = {"action_index": i, "payload_hash": _proposal(client)["actions"][i]["payload_hash"]}
    return client.post(
        "/cases/CASE-0001/executions", json={**body, **over}, headers={"Idempotency-Key": key}
    )


def _state(client) -> str:
    return client.get("/cases/CASE-0001").json()["state"]


def _executions(session) -> int:
    return session.scalar(sa.select(sa.func.count()).select_from(ExecutionRow))


def _events(session) -> list[str]:
    return list(session.scalars(sa.select(AuditEventRow.event).order_by(AuditEventRow.seq)))


# ------------------------------------------------------------------ proposal


def test_case_awaits_approval_after_create(client):
    assert _state(client) == "AWAITING_APPROVAL"


def test_proposal_actions_and_hashes(client):
    p = _proposal(client)
    assert p["case_ref"] == "CASE-0001"
    assert [a["action_type"] for a in p["actions"]] == ACTIONS
    assert [a["index"] for a in p["actions"]] == [0, 1, 2, 3]
    for a in p["actions"]:
        assert a["payload_hash"] == sha256(canonical(a["payload"]))
    broker = p["actions"][1]
    assert broker["risk"] == "regulated_write"
    assert broker["required_role"] == "licensed_broker"
    assert broker["payload"]["to_hts"] == "8471.50.0150"
    assert p["actions"][0]["payload"]["requested"] == "1840"


def test_proposal_keeps_facts_assumptions_and_money_apart(client):
    p = _proposal(client)
    assert any(f.startswith("WEIGHT_VARIANCE") for f in p["facts"])
    assert any("transposition" in a for a in p["assumptions"])
    assert p["open_questions"] == [
        "Has the entry summary already been filed? (decides amend vs PSC)"
    ]
    # README figures; money as Decimal strings, never JSON numbers
    assert p["money"] == {
        "duty_as_declared": "0.00",
        "duty_as_proposed": "0.00",
        "duty_delta": "0.00",
        "mpf": "519.60",
        "hmf": "187.50",
        "demurrage_accrued": "1000.00",
        "demurrage_next_day": "300.00",
    }


def test_no_proposal_for_escalated_case(session, data_dir, tools):
    c = _make(session, data_dir, tools)  # empty rates table -> ESCALATED
    assert c.post("/cases", json=BODY).json()["state"] == "ESCALATED"
    _assert_error(c.get("/cases/CASE-0001/proposal"), 404, "not_found")
    body = {"action_index": 0, "approver": "u", "role": "coordinator", "payload_hash": "0" * 64}
    _assert_error(c.post("/cases/CASE-0001/approvals", json=body), 409, "invalid_state")


def test_unknown_case_proposal_404(client):
    _assert_error(client.get("/cases/NOPE/proposal"), 404, "not_found")


# ------------------------------------------------------------------ approve


def test_approve(client, session):
    r = _approve(client, 0)
    assert r.status_code == 201
    body = r.json()
    assert body["action_index"] == 0
    assert body["decision"] == "approve"
    assert body["payload_hash"] == _proposal(client)["actions"][0]["payload_hash"]
    assert body["created_at"]
    assert _events(session)[-1] == "approval"
    assert _state(client) == "AWAITING_APPROVAL"


def test_approve_regulated_with_licence(client):
    r = _approve(client, 1)
    assert r.status_code == 201
    assert r.json()["licence_id"] == LICENCE


def test_approve_wrong_hash_409(client):
    _assert_error(_approve(client, 0, payload_hash="a" * 64), 409, "payload_mismatch")


def test_approve_wrong_role_403(client):
    _assert_error(_approve(client, 1, role="coordinator", licence_id=LICENCE), 403, "forbidden")


def test_approve_regulated_without_licence_403(client):
    body = _approval(client, 1)
    del body["licence_id"]
    _assert_error(client.post("/cases/CASE-0001/approvals", json=body), 403, "forbidden")


def test_second_decision_409(client):
    assert _approve(client, 0).status_code == 201
    _assert_error(_approve(client, 0, decision="reject"), 409, "conflict")


def test_unknown_action_422(client):
    body = {**_approval(client, 0), "action_index": 9}
    _assert_error(client.post("/cases/CASE-0001/approvals", json=body), 422, "unknown_action")


@pytest.mark.parametrize(
    "over",
    [
        {"payload_hash": "XYZ"},
        {"payload_hash": "A" * 64},
        {"decision": "maybe"},
        {"action_index": -1},
        {"approver": ""},
        {"extra": 1},
    ],
)
def test_invalid_approval_body_422(client, over):
    body = {**_approval(client, 0), **over}
    _assert_error(client.post("/cases/CASE-0001/approvals", json=body), 422, "validation_error")


def _approvals(session) -> int:
    return session.scalar(sa.select(sa.func.count()).select_from(ApprovalRow))


@pytest.mark.parametrize("blank", [" ", "   ", "\t", " \n "])
def test_blank_approver_422_and_nothing_written(client, session, blank):
    _assert_error(_approve(client, 0, approver=blank), 422, "validation_error")
    assert _approvals(session) == 0


@pytest.mark.parametrize("blank", [" ", "   ", "\t"])
def test_blank_licence_422_and_nothing_written(client, session, blank):
    _assert_error(_approve(client, 1, licence_id=blank), 422, "validation_error")
    assert _approvals(session) == 0


def test_regulated_without_licence_writes_nothing(client, session):
    body = _approval(client, 1)
    del body["licence_id"]
    _assert_error(client.post("/cases/CASE-0001/approvals", json=body), 403, "forbidden")
    assert _approvals(session) == 0


def test_all_rejected_returns_to_investigating(client):
    for i in range(4):
        assert _approve(client, i, decision="reject").status_code == 201
    assert _state(client) == "INVESTIGATING"


# ------------------------------------------------------------------ execute


def test_execute_once(client, session, tools):
    _approve(client, 0)
    r = _execute(client, 0, "key-0001")
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "applied"
    assert body["idempotency_key"] == "key-0001"
    assert body["action_type"] == "request_bl_correction"
    assert body["ref"] == "REQUEST_BL_CORRECTION-0001"
    assert "idempotent-replayed" not in r.headers
    assert len(tools.applied) == 1
    payload = _proposal(client)["actions"][0]["payload"]
    assert set(tools.applied) == {idempotency_key("CASE-0001", "request_bl_correction", payload)}
    assert _executions(session) == 1
    assert _state(client) == "EXECUTING"
    assert _events(session)[-1] == "executed"


def test_repeat_execute_same_result_no_second_write(client, session, tools):
    _approve(client, 0)
    first = _execute(client, 0, "key-0001")
    calls = list(tools.calls)
    second = _execute(client, 0, "key-0001")
    assert second.status_code == 200
    assert second.headers["idempotent-replayed"] == "true"
    assert second.json() == first.json()
    assert tools.calls == calls
    assert len(tools.applied) == 1
    assert _executions(session) == 1


def test_same_key_changed_payload_409(client, tools):
    _approve(client, 0)
    _approve(client, 3)
    _execute(client, 0, "key-0001")
    calls = list(tools.calls)
    _assert_error(
        _execute(client, 0, "key-0001", payload_hash="b" * 64), 409, "idempotency_key_reused"
    )
    _assert_error(_execute(client, 3, "key-0001"), 409, "idempotency_key_reused")
    assert tools.calls == calls


def test_new_key_for_executed_action_409_no_write(client, session, tools):
    _approve(client, 0)
    _execute(client, 0, "key-0001")
    calls = list(tools.calls)
    _assert_error(_execute(client, 0, "key-0002"), 409, "already_executed")
    assert tools.calls == calls
    assert _executions(session) == 1


def test_execute_unapproved_409(client, tools):
    _assert_error(_execute(client, 0, "key-0001"), 409, "not_approved")
    assert tools.calls == []


def test_execute_rejected_409(client, tools):
    _approve(client, 0, decision="reject")
    _assert_error(_execute(client, 0, "key-0001"), 409, "not_approved")
    assert tools.calls == []


def test_execute_hash_differs_from_approval_409(client, tools):
    _approve(client, 0)
    _assert_error(_execute(client, 0, "key-0001", payload_hash="c" * 64), 409, "payload_mismatch")
    assert tools.calls == []


def test_execute_payload_changed_after_approval_409(client, session, tools):
    _approve(client, 0)
    approved_hash = _proposal(client)["actions"][0]["payload_hash"]
    session.execute(
        sa.text(
            "UPDATE proposals SET actions = jsonb_set(actions, '{0,payload,requested}', '\"9999\"')"
        )
    )
    _assert_error(
        _execute(client, 0, "key-0001", payload_hash=approved_hash), 409, "payload_mismatch"
    )
    assert tools.calls == []


def test_execute_missing_key_422(client):
    _approve(client, 0)
    r = client.post(
        "/cases/CASE-0001/executions",
        json={"action_index": 0, "payload_hash": _proposal(client)["actions"][0]["payload_hash"]},
    )
    _assert_error(r, 422, "validation_error")


@pytest.mark.parametrize("key", ["short", "has space here", "x" * 129])
def test_execute_bad_key_422(client, key):
    _approve(client, 0)
    _assert_error(_execute(client, 0, key), 422, "validation_error")


def test_execute_unknown_action_422(client):
    _assert_error(_execute(client, 0, "key-0001", action_index=7), 422, "unknown_action")


def test_execute_unknown_case_404(client):
    r = client.post(
        "/cases/NOPE/executions",
        json={"action_index": 0, "payload_hash": "0" * 64},
        headers={"Idempotency-Key": "key-0001"},
    )
    _assert_error(r, 404, "not_found")


def test_timeout_after_apply_checks_status_one_write(session, data_dir):
    tools = MockToolServer(timeout_after_apply={"send_dd_dispute"})
    RateRepository(session).import_json(data_dir / "rates.json")
    c = _make(session, data_dir, tools)
    c.post("/cases", json=BODY)
    _approve(c, 2)
    r = _execute(c, 2, "key-0003")
    assert r.status_code == 201
    assert r.json()["tool_status"] == "applied_confirmed_after_timeout"
    assert len(tools.calls) == 1
    assert len(tools.applied) == 1
    assert "timeout" in _events(session)


def test_pending_execution_is_not_retried(client, session, tools):
    _approve(client, 0)
    _execute(client, 0, "key-0001")
    session.execute(sa.update(ExecutionRow).values(status="pending"))
    calls = list(tools.calls)
    _assert_error(_execute(client, 0, "key-0001"), 409, "execution_in_progress")
    assert tools.calls == calls


# ------------------------------------------------------------------ end to end


def test_end_to_end_zxou8849202_resolves(client, session, tools):
    for i in range(4):
        assert _approve(client, i).status_code == 201
    for i in range(4):
        assert _execute(client, i, f"key-e2e-{i}").status_code == 201
    assert _state(client) == "RESOLVED"
    assert len(tools.applied) == 4
    assert _executions(session) == 4
    # repeat every execute: same results, still 4 writes
    for i in range(4):
        assert _execute(client, i, f"key-e2e-{i}").status_code == 200
    assert len(tools.applied) == 4
    assert len(tools.calls) == 4
    events = _events(session)
    assert events.count("approval") == 4
    assert events.count("executed") == 4
    assert AuditRepository(session).verify() == (True, None)
    states = [
        e.data["to"]
        for e in session.scalars(sa.select(AuditEventRow).order_by(AuditEventRow.seq))
        if e.event == "state_change"
    ]
    assert states[-4:] == ["AWAITING_APPROVAL", "EXECUTING", "VERIFYING", "RESOLVED"]
    row = session.scalars(sa.select(CaseRow)).one()
    assert row.state == "RESOLVED"


def test_partly_rejected_resolves_after_approved_run(client, tools):
    _approve(client, 0, decision="reject")
    for i in (1, 2, 3):
        _approve(client, i)
    for i in (1, 2):
        assert _execute(client, i, f"key-part-{i}").status_code == 201
    assert _state(client) == "EXECUTING"
    assert _execute(client, 3, "key-part-3").status_code == 201
    assert _state(client) == "RESOLVED"
    assert len(tools.applied) == 3


def test_resolved_case_rejects_new_approval(client):
    for i in range(4):
        _approve(client, i)
    for i in range(4):
        assert _execute(client, i, f"key-res-{i}").status_code == 201
    _assert_error(_approve(client, 0), 409, "invalid_state")


def test_openapi_lists_new_paths(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert {
        "/cases/{case_ref}/proposal",
        "/cases/{case_ref}/approvals",
        "/cases/{case_ref}/executions",
    } <= set(paths)
    params = paths["/cases/{case_ref}/executions"]["post"]["parameters"]
    assert any(p["name"] == "Idempotency-Key" and p["in"] == "header" for p in params)
    assert "403" in paths["/cases/{case_ref}/approvals"]["post"]["responses"]


# ------------------------------------------------------------------ B8: a durable target, hash-checked


def test_default_target_is_durable(data_dir):
    from freight_exceptions.case_execute import DurableTarget

    assert isinstance(create_app(data_dir=data_dir).state.tools, DurableTarget)
    assert isinstance(
        create_app(data_dir=data_dir, tools=MockToolServer()).state.tools, MockToolServer
    )


class AlteredStatus(MockToolServer):
    """The target accepted the write but now reports another payload for one action type."""

    def __init__(self, action_type):
        super().__init__()
        self.altered = action_type

    def status(self, key):
        found = super().status(key)
        if found is not None and found["action_type"] == self.altered:
            return {**found, "payload": {**found["payload"], "status": "RELEASED"}}
        return found


def test_verify_compares_the_stored_payload_hash_not_only_the_key(data_dir, session):
    RateRepository(session).import_json(data_dir / "rates.json")
    tools = AlteredStatus("update_erp_status")
    client = _make(session, data_dir, tools)
    assert client.post("/cases", json=BODY).status_code == 201
    for i in range(4):
        assert _approve(client, i).status_code == 201
    for i in range(4):
        assert _execute(client, i, f"key-alt-{i}").status_code == 201
    assert _state(client) == "INVESTIGATING"  # the key exists, the payload differs
    why = [
        e.data["why"]
        for e in session.scalars(sa.select(AuditEventRow).order_by(AuditEventRow.seq))
        if e.event == "state_change"
    ]
    assert why[-1] == "verification mismatch"


def test_verify_with_the_right_payloads_still_resolves(client, tools):
    for i in range(4):
        _approve(client, i)
    for i in range(4):
        _execute(client, i, f"key-ok-{i}")
    assert _state(client) == "RESOLVED"
