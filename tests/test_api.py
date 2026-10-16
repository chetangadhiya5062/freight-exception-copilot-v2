"""API tests: FastAPI TestClient on the rolled-back Postgres session from conftest.py."""

import shutil

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from freight_exceptions.api import create_app, get_session
from freight_exceptions.cli import import_rates
from freight_exceptions.orm import AuditEventRow
from freight_exceptions.repositories import AuditRepository, RateRepository

BODY = {"case_ref": "CASE-0001", "scenario": "scenario_mscu8849201"}


def _client(session, data_dir) -> TestClient:
    app = create_app(data_dir=data_dir)
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


@pytest.fixture
def client(session, data_dir):
    RateRepository(session).import_json(data_dir / "rates.json")
    return _client(session, data_dir)


def _assert_error(resp, status: int, code: str) -> dict:
    assert resp.status_code == status
    body = resp.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body["error"]


def _has_number(obj) -> bool:
    if isinstance(obj, bool):
        return False
    if isinstance(obj, (int, float)):
        return True
    if isinstance(obj, dict):
        return any(_has_number(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_number(v) for v in obj)
    return False


def test_create_case(client):
    r = client.post("/cases", json=BODY)
    assert r.status_code == 201
    assert r.headers["location"] == "/cases/CASE-0001"
    body = r.json()
    assert body["case_ref"] == "CASE-0001"
    assert body["container_no"] == "MSCU8849201"
    assert body["state"] == "AWAITING_APPROVAL"
    assert body["finding_count"] == 3
    assert body["created_at"]


def test_get_case(client):
    client.post("/cases", json=BODY)
    r = client.get("/cases/CASE-0001")
    assert r.status_code == 200
    assert r.json()["case_ref"] == "CASE-0001"
    assert r.json()["finding_count"] == 3


def test_findings_have_evidence_and_no_json_numbers(client):
    client.post("/cases", json=BODY)
    r = client.get("/cases/CASE-0001/findings")
    assert r.status_code == 200
    findings = r.json()
    assert [f["rule_id"] for f in findings] == ["WEIGHT_VARIANCE", "HTS_MISMATCH", "LOW_CONFIDENCE"]
    for f in findings:
        assert f["evidence"], f
        assert not _has_number(f["values"]), f
    assert findings[0]["values"] == {"packing_list": "1840", "house_bl": "1480"}
    assert findings[0]["evidence"] == [
        "PL-88231#p1[380, 480, 440, 494]",
        "HBL-SGN-55120#p1[470, 400, 530, 414]",
    ]
    assert "transposition" in findings[0]["hypothesis"]
    assert findings[2]["values"] == {"net_weight_kg": "1680"}


def _audit(session) -> list[AuditEventRow]:
    return list(session.scalars(sa.select(AuditEventRow).order_by(AuditEventRow.seq)))


def test_audit_chain_written_and_intact(client, session):
    client.post("/cases", json=BODY)
    events = [e.event for e in _audit(session)]
    assert events == [
        "case_created",
        "state_change",
        "reconciled",
        "tree_search",
        "computed",
        "proposal",
        "state_change",
        "state_change",
    ]
    assert _audit(session)[0].data == {
        "case_ref": "CASE-0001",
        "scenario": "scenario_mscu8849201",
        "as_of": "2026-10-07",
    }
    assert AuditRepository(session).verify() == (True, None)


@pytest.mark.parametrize("path", ["/cases/NOPE", "/cases/NOPE/findings"])
def test_unknown_case_404(client, path):
    err = _assert_error(client.get(path), 404, "not_found")
    assert "NOPE" in err["message"]


def test_duplicate_case_ref_409(client):
    assert client.post("/cases", json=BODY).status_code == 201
    _assert_error(client.post("/cases", json=BODY), 409, "conflict")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"case_ref": "CASE-0001"},
        {"scenario": "scenario_mscu8849201"},
        {"case_ref": "", "scenario": "scenario_mscu8849201"},
        {"case_ref": "CASE-0001", "scenario": "scenario_mscu8849201", "extra": 1},
        {"case_ref": 12, "scenario": "scenario_mscu8849201"},
        {"case_ref": "CASE-0001", "scenario": "../data"},
        {"case_ref": "CASE-0001", "scenario": "scenario_../../etc"},
        {"case_ref": "CASE-0001", "scenario": "/etc/passwd"},
        {"case_ref": "CASE-0001", "scenario": "Scenario_X"},
        {"case_ref": "CASE-0001", "scenario": "scenario_mscu8849201", "as_of": "07/10/2026"},
    ],
)
def test_invalid_body_422(client, body):
    err = _assert_error(client.post("/cases", json=body), 422, "validation_error")
    assert err["details"]


def test_malformed_json_422(client):
    r = client.post("/cases", content="{not json", headers={"content-type": "application/json"})
    _assert_error(r, 422, "validation_error")


def test_unknown_scenario_422(client):
    body = {"case_ref": "CASE-0001", "scenario": "scenario_does_not_exist"}
    err = _assert_error(client.post("/cases", json=body), 422, "unknown_scenario")
    assert "scenario_does_not_exist" in err["message"]
    assert client.get("/cases/CASE-0001").status_code == 404


def _computed(session) -> list[dict]:
    return [e.data for e in _audit(session) if e.event == "computed"]


def test_as_of_changes_demurrage(client, session):
    """Hand-computed: LFD 2 Oct; 7 Oct = USD 1000 accrued (README); 10 Oct adds 3 x USD 300."""
    assert client.post("/cases", json={**BODY, "as_of": "2026-10-10"}).status_code == 201
    assert client.post("/cases", json={**BODY, "case_ref": "C2"}).status_code == 201
    later, default = _computed(session)
    assert default["demurrage_accrued"] == "1000.00"
    assert later["demurrage_accrued"] == "1900.00"
    assert _audit(session)[0].data["as_of"] == "2026-10-10"


def test_empty_rate_table_escalates(session, data_dir):
    """No rate in the table: the case escalates; nothing falls back to a guessed rate."""
    client = _client(session, data_dir)
    r = client.post("/cases", json=BODY)
    assert r.status_code == 201
    assert r.json()["state"] == "ESCALATED"
    assert r.json()["finding_count"] == 3
    assert _computed(session) == []
    last = _audit(session)[-1]
    assert last.event == "state_change" and last.data["to"] == "ESCALATED"
    assert "No rate" in last.data["why"]


def test_missing_documents_waits(session, data_dir, tmp_path):
    folder = tmp_path / "scenario_nodocs"
    shutil.copytree(data_dir / "scenario_mscu8849201", folder)
    for p in (folder / "documents").glob("*.json"):
        p.unlink()
    shutil.copy(data_dir / "tariff_tree_subset.json", tmp_path)
    RateRepository(session).import_json(data_dir / "rates.json")
    client = _client(session, tmp_path)
    r = client.post("/cases", json={"case_ref": "C3", "scenario": "scenario_nodocs"})
    assert r.status_code == 201
    assert r.json()["state"] == "WAITING_DOCS"
    assert r.json()["finding_count"] == 0
    assert client.get("/cases/C3/findings").json() == []


def test_openapi_lists_paths_and_error_schema(client):
    r = client.get("/openapi.json")
    assert r.status_code == 200
    spec = r.json()
    assert set(spec["paths"]) >= {"/cases", "/cases/{case_ref}", "/cases/{case_ref}/findings"}
    assert "ErrorOut" in spec["components"]["schemas"]
    assert "404" in spec["paths"]["/cases/{case_ref}"]["get"]["responses"]
    assert "409" in spec["paths"]["/cases"]["post"]["responses"]


def test_docs_page_loads(client):
    r = client.get("/docs")
    assert r.status_code == 200
    assert "swagger-ui" in r.text.lower()


def test_framework_errors_use_error_format(client):
    _assert_error(client.delete("/cases/CASE-0001"), 405, "method_not_allowed")
    _assert_error(client.get("/nope"), 404, "not_found")


def test_import_rates_once(session, data_dir):
    assert import_rates(session, data_dir / "rates.json") == 5
    assert import_rates(session, data_dir / "rates.json") == 0
    assert len(RateRepository(session).table().entries) == 5
