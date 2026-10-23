"""API tests: FastAPI TestClient on the rolled-back Postgres session from conftest.py."""

import shutil

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from freight_exceptions.api import create_app, get_session
from freight_exceptions.cli import import_rates
from freight_exceptions.orm import AuditEventRow
from freight_exceptions.repositories import AuditRepository, RateRepository

BODY = {"case_ref": "CASE-0001", "scenario": "scenario_zxou8849202"}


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
    assert body["container_no"] == "ZXOU8849202"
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
        "bm25_search",
        "computed",
        "proposal",
        "state_change",
        "state_change",
    ]
    assert _audit(session)[0].data == {
        "case_ref": "CASE-0001",
        "scenario": "scenario_zxou8849202",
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
        {"scenario": "scenario_zxou8849202"},
        {"case_ref": "", "scenario": "scenario_zxou8849202"},
        {"case_ref": "CASE-0001", "scenario": "scenario_zxou8849202", "extra": 1},
        {"case_ref": 12, "scenario": "scenario_zxou8849202"},
        {"case_ref": "CASE-0001", "scenario": "../data"},
        {"case_ref": "CASE-0001", "scenario": "scenario_../../etc"},
        {"case_ref": "CASE-0001", "scenario": "/etc/passwd"},
        {"case_ref": "CASE-0001", "scenario": "Scenario_X"},
        {"case_ref": "CASE-0001", "scenario": "scenario_zxou8849202", "as_of": "07/10/2026"},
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
    shutil.copytree(data_dir / "scenario_zxou8849202", folder)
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


def test_computed_audit_entry_names_the_rate_behind_each_figure(client, session):
    """B9: every figure in the audit log traces to a rate key, its start date and its source."""
    assert client.post("/cases", json=BODY).status_code == 201
    [computed] = _computed(session)
    used = computed["rates_used"]
    assert set(used) == {"duty_as_declared", "duty_as_proposed", "mpf", "hmf"}
    assert used["duty_as_declared"][0] == {
        "key": "duty:8471.30.0100",
        "valid_from": "2026-01-01",
        "source": "USITC HTS 8471.30.01 general rate: Free",
    }
    assert used["mpf"][0]["key"] == "fee:MPF" and used["mpf"][0]["source"]
    assert used["hmf"][0]["valid_from"] == "2000-01-01"


def test_create_case_stores_documents_and_fields_that_findings_point_at(client, session):
    """B9 / rule 2: every box reference in a finding resolves to a stored field of the same case."""
    assert client.post("/cases", json=BODY).status_code == 201
    docs = session.execute(
        sa.text("SELECT doc_ref, doc_type, sha256 FROM documents ORDER BY doc_ref")
    ).all()
    assert {d.doc_type for d in docs} == {
        "commercial_invoice",
        "packing_list",
        "house_bl",
        "entry_summary_draft",
    }
    assert all(len(d.sha256) == 64 for d in docs)
    n_fields = session.execute(sa.text("SELECT count(*) FROM extracted_fields")).scalar_one()
    assert n_fields == 22  # invoice 8, packing list 4, house B/L 5, entry draft 5

    refs = {
        ref
        for f in client.get("/cases/CASE-0001/findings").json()
        for ref in f["evidence"]
        if not ref.startswith("tool:")
    }
    assert refs
    stored = {
        f"{r.doc_ref}#p{r.page}{r.bbox}"
        for r in session.execute(
            sa.text(
                "SELECT d.doc_ref, e.page, e.bbox FROM extracted_fields e "
                "JOIN documents d ON d.id = e.document_id"
            )
        )
    }
    assert refs <= stored


def test_two_cases_from_one_scenario_each_store_the_documents(client, session):
    assert client.post("/cases", json=BODY).status_code == 201
    assert client.post("/cases", json={**BODY, "case_ref": "CASE-0002"}).status_code == 201
    assert session.execute(sa.text("SELECT count(*) FROM documents")).scalar_one() == 8


def test_unhandled_error_returns_error_out_without_internals(
    session, data_dir, monkeypatch, caplog
):
    RateRepository(session).import_json(data_dir / "rates.json")
    app = create_app(data_dir=data_dir)
    app.dependency_overrides[get_session] = lambda: session

    def boom(*args, **kwargs):
        raise RuntimeError("secret /internal/path")

    monkeypatch.setattr("freight_exceptions.api.investigate", boom)
    quiet = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level("ERROR"):
        r = quiet.post("/cases", json=BODY)
    err = _assert_error(r, 500, "internal_error")
    assert r.headers["content-type"].startswith("application/json")
    assert err["details"] == []
    for leak in ("secret", "/internal/path", "Traceback", "RuntimeError"):
        assert leak not in r.text
    assert "secret /internal/path" in caplog.text


# as_of bounds: the scenario's entry_date is 2026-09-30, discharged_on 2026-09-28.
# Upper bound: 5 years from entry (19 CFR 163.4 record retention, docs/design.md).
def test_as_of_five_years_after_entry_is_accepted(client):
    assert client.post("/cases", json={**BODY, "as_of": "2031-09-30"}).status_code == 201


def test_as_of_after_the_five_year_bound_is_rejected(client):
    r = client.post("/cases", json={**BODY, "as_of": "2031-10-01"})
    _assert_error(r, 422, "as_of_out_of_range")
    assert client.get("/cases/CASE-0001").status_code == 404


def test_as_of_year_9999_is_rejected_not_a_500(client):
    _assert_error(
        client.post("/cases", json={**BODY, "as_of": "9999-12-31"}), 422, "as_of_out_of_range"
    )


@pytest.mark.parametrize("as_of", ["2026-09-27", "2026-09-29"])
def test_as_of_before_discharge_or_entry_gives_zero_demurrage(client, as_of):
    r = client.post("/cases", json={**BODY, "as_of": as_of})
    assert r.status_code == 201, r.text
    money = client.get("/cases/CASE-0001/proposal").json()["money"]
    assert money["demurrage_accrued"] == "0.00", money
    assert all(not v.startswith("-") for v in money.values()), money


def test_years_after_handles_feb_29():
    from datetime import date

    from freight_exceptions.api import _years_after

    assert _years_after(date(2028, 2, 29), 5) == date(2033, 2, 28)
    assert _years_after(date(2026, 9, 30), 5) == date(2031, 9, 30)
