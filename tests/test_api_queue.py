"""M16.1: the queue (GET /cases) and the review routes (GET /cases/{ref}/review, ADR-039)."""

import pytest

from freight_exceptions.repositories import RateRepository
from tests.test_api import BODY, _assert_error, _client, _has_number

ADR_039_REASONS = {
    "ocr_missing",
    "ocr_disagrees",
    "vlm_missing",
    "CONTAINER_MISMATCH",
    "QUANTITY_MISMATCH",
    "WEIGHT_VARIANCE",
    "HTS_MISMATCH",
    "VALUE_MISMATCH",
    "ORIGIN_MISMATCH",
    "CONSIGNEE_MISMATCH",
    "UNREADABLE_NUMBER",
}

# The whole golden case (CASE-0001, scenario_zxou8849202), exact equality: a change to route()
# or to the page rebuild changes this table. Live cases store one reading per field, so no
# second (OCR) reading exists and every routed field carries ocr_missing (ADR-040).
EXPECTED_REVIEW: dict[tuple[str, str], list[str]] = {
    ("CI-88231", "container_no"): ["ocr_missing"],
    ("CI-88231", "description"): [],
    ("CI-88231", "quantity"): ["ocr_missing"],
    ("CI-88231", "gross_weight_kg"): ["ocr_missing"],
    ("CI-88231", "total_value_usd"): ["ocr_missing"],
    ("CI-88231", "hts_code"): ["HTS_MISMATCH", "ocr_missing"],
    ("CI-88231", "country_of_origin"): ["ocr_missing"],
    ("CI-88231", "consignee"): ["ocr_missing"],
    ("PL-88231", "container_no"): ["ocr_missing"],
    ("PL-88231", "quantity"): ["ocr_missing"],
    ("PL-88231", "gross_weight_kg"): ["WEIGHT_VARIANCE", "ocr_missing"],
    ("PL-88231", "net_weight_kg"): ["ocr_missing"],
    ("HBL-SGN-55120", "container_no"): ["ocr_missing"],
    ("HBL-SGN-55120", "quantity"): ["ocr_missing"],
    ("HBL-SGN-55120", "gross_weight_kg"): ["WEIGHT_VARIANCE", "ocr_missing"],
    ("HBL-SGN-55120", "consignee"): ["ocr_missing"],
    ("HBL-SGN-55120", "country_of_origin"): ["ocr_missing"],
    ("7501-DRAFT-ABC12345678", "container_no"): ["ocr_missing"],
    ("7501-DRAFT-ABC12345678", "hts_code"): ["HTS_MISMATCH", "ocr_missing"],
    ("7501-DRAFT-ABC12345678", "total_value_usd"): ["ocr_missing"],
    ("7501-DRAFT-ABC12345678", "country_of_origin"): ["ocr_missing"],
    ("7501-DRAFT-ABC12345678", "consignee"): ["ocr_missing"],
}


@pytest.fixture
def client(session, data_dir):
    RateRepository(session).import_json(data_dir / "rates.json")
    return _client(session, data_dir)


def test_empty_queue(client):
    r = client.get("/cases")
    assert r.status_code == 200
    assert r.json() == []


def test_queue_lists_cases_newest_first(client):
    for ref in ("CASE-0001", "CASE-0002", "CASE-0003"):
        assert client.post("/cases", json={**BODY, "case_ref": ref}).status_code == 201
    r = client.get("/cases")
    assert r.status_code == 200
    rows = r.json()
    assert [c["case_ref"] for c in rows] == ["CASE-0003", "CASE-0002", "CASE-0001"]
    assert set(rows[0]) == {"case_ref", "container_no", "state", "finding_count", "created_at"}
    assert rows[0]["finding_count"] == 3


def test_queue_limit(client):
    for ref in ("CASE-0001", "CASE-0002", "CASE-0003"):
        client.post("/cases", json={**BODY, "case_ref": ref})
    r = client.get("/cases", params={"limit": 2})
    assert [c["case_ref"] for c in r.json()] == ["CASE-0003", "CASE-0002"]


@pytest.mark.parametrize("limit", [0, -1, 201, "x"])
def test_queue_limit_out_of_range(client, limit):
    r = client.get("/cases", params={"limit": limit})
    _assert_error(r, 422, "validation_error")


def test_review_unknown_case(client):
    _assert_error(client.get("/cases/NOPE/review"), 404, "not_found")


def test_review_golden_case_in_full(client):
    client.post("/cases", json=BODY)
    r = client.get("/cases/CASE-0001/review")
    assert r.status_code == 200
    body = r.json()
    assert body["case_ref"] == "CASE-0001"
    assert body["second_reading"] == "not_stored"
    got = {(f["doc_ref"], f["field"]): f["reasons"] for f in body["fields"]}
    assert len(got) == len(body["fields"])
    assert got == EXPECTED_REVIEW


def test_review_reasons_are_adr_039_reasons(client):
    client.post("/cases", json=BODY)
    for f in client.get("/cases/CASE-0001/review").json()["fields"]:
        assert set(f["reasons"]) <= ADR_039_REASONS
        assert f["reasons"] == sorted(f["reasons"])


def test_review_has_no_json_numbers(client):
    client.post("/cases", json=BODY)
    assert not _has_number(client.get("/cases/CASE-0001/review").json())


def test_review_shows_stored_values_as_stored(client):
    client.post("/cases", json=BODY)
    fields = client.get("/cases/CASE-0001/review").json()["fields"]
    by = {(f["doc_ref"], f["field"]): f["value"] for f in fields}
    assert by[("CI-88231", "total_value_usd")] == "150000.00"
