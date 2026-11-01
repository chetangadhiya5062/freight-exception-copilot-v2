"""M16.1: the queue (GET /cases) and the review routes (GET /cases/{ref}/review, ADR-039)."""

import json

import pytest

from freight_exceptions.models import Finding
from freight_exceptions.orm import CaseRow, ProposalAmountRow, ProposalRow
from freight_exceptions.repositories import FindingRepository, RateRepository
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
    assert set(rows[0]) == {
        "case_ref",
        "container_no",
        "state",
        "finding_count",
        "created_at",
        "top_severity",
        "demurrage_accrued",
    }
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


COORDINATES = {"page", "bbox", "page_frame"}  # integers by design (M16.2): not money, not values


def test_review_has_no_json_numbers_except_coordinates(client):
    client.post("/cases", json=BODY)
    body = client.get("/cases/CASE-0001/review").json()
    for f in body["fields"]:
        assert not _has_number({k: v for k, v in f.items() if k not in COORDINATES}), f
    assert not _has_number({k: v for k, v in body.items() if k not in COORDINATES | {"fields"}})


def test_review_shows_stored_values_as_stored(client):
    client.post("/cases", json=BODY)
    fields = client.get("/cases/CASE-0001/review").json()["fields"]
    by = {(f["doc_ref"], f["field"]): f["value"] for f in fields}
    assert by[("CI-88231", "total_value_usd")] == "150000.00"


# ------------------------------------------------------------------ M16.2: evidence boxes

FRAME = {"width": 612, "height": 792, "origin": "top-left", "units": "stored bbox units"}


def _scenario_boxes(scenario_dir):
    """(doc_id, field) -> (page, bbox) as written in the scenario files, the source of truth."""
    out = {}
    for f in sorted((scenario_dir / "documents").glob("*.json")):
        d = json.loads(f.read_text())
        for name, v in d["fields"].items():
            out[(d["doc_id"], name)] = (v["page"], v["bbox"])
    return out


def test_review_fields_carry_structured_page_and_bbox(client, scenario_dir):
    client.post("/cases", json=BODY)
    fields = client.get("/cases/CASE-0001/review").json()["fields"]
    want = _scenario_boxes(scenario_dir)
    assert {(f["doc_ref"], f["field"]) for f in fields} == set(want)
    for f in fields:
        page, bbox = want[(f["doc_ref"], f["field"])]
        assert (f["page"], f["bbox"]) == (page, bbox), f
        assert type(f["page"]) is int and all(type(v) is int for v in f["bbox"])
        assert len(f["bbox"]) == 4


def test_review_page_frame_is_stated_and_holds_every_box(client):
    client.post("/cases", json=BODY)
    body = client.get("/cases/CASE-0001/review").json()
    assert body["page_frame"] == FRAME
    for f in body["fields"]:
        x0, y0, x1, y1 = f["bbox"]
        assert 0 <= x0 < x1 <= FRAME["width"] and 0 <= y0 < y1 <= FRAME["height"], f


def test_findings_carry_evidence_boxes_resolved_by_equality(client, scenario_dir):
    client.post("/cases", json=BODY)
    want = {
        f"{doc}#p{page}{bbox}": (doc, page, bbox)
        for (doc, _), (page, bbox) in _scenario_boxes(scenario_dir).items()
    }
    for f in client.get("/cases/CASE-0001/findings").json():
        for ref in f["evidence"]:
            assert ref in want or ref.startswith("tool:"), ref
        boxes = f["evidence_boxes"]
        assert [b["ref"] for b in boxes] == [r for r in f["evidence"] if r in want]
        for b in boxes:
            assert (b["doc_ref"], b["page"], b["bbox"]) == want[b["ref"]]


def test_a_case_with_no_documents_has_no_review_fields(session, client):
    session.add(CaseRow(case_ref="CASE-EMPTY", container_no=None, state="OPEN"))
    session.flush()
    body = client.get("/cases/CASE-EMPTY/review").json()
    assert body["fields"] == [] and body["page_frame"] == FRAME


# --- M19.3: the queue shows top severity and demurrage accrued, read from stored data ----------


def test_queue_row_has_top_severity_and_stored_demurrage_string(session, client):
    assert client.post("/cases", json=BODY).status_code == 201
    row = client.get("/cases").json()[0]
    sev = {"info": 0, "warning": 1, "critical": 2}
    stored = [f.severity for f in FindingRepository(session).list_for_case(_case_id(session))]
    assert row["top_severity"] == max(stored, key=sev.__getitem__) == "critical"
    prop = session.query(ProposalRow).one()
    amount = (
        session.query(ProposalAmountRow)
        .filter_by(proposal_id=prop.id, label="demurrage_accrued")
        .one()
    )
    assert row["demurrage_accrued"] == str(amount.amount)
    assert isinstance(row["demurrage_accrued"], str)


def _case_id(session):
    return session.query(CaseRow).one().id


def test_get_case_carries_the_same_fields_as_the_queue(client):
    assert client.post("/cases", json=BODY).status_code == 201
    one = client.get(f"/cases/{BODY['case_ref']}").json()
    assert one == client.get("/cases").json()[0]


def test_case_without_findings_or_proposal_has_none(session, client):
    session.add(CaseRow(case_ref="CASE-EMPTY", container_no=None, state="OPEN"))
    session.flush()
    row = client.get("/cases").json()[0]
    assert row["top_severity"] is None
    assert row["demurrage_accrued"] is None


def test_top_severity_orders_critical_over_warning_over_info(session, client):
    ev = ["tool:extract:D#p1/x"]
    for ref, sevs in (
        ("CASE-A", ["info", "warning"]),
        ("CASE-B", ["info"]),
        ("CASE-C", ["warning", "critical", "info"]),
    ):
        row = CaseRow(case_ref=ref, container_no=None, state="OPEN")
        session.add(row)
        session.flush()
        for i, sv in enumerate(sevs):
            FindingRepository(session).add(row.id, Finding(f"R{i}", sv, "m", {}, ev))
    top = {r["case_ref"]: r["top_severity"] for r in client.get("/cases").json()}
    assert top == {"CASE-A": "warning", "CASE-B": "info", "CASE-C": "critical"}


def test_demurrage_is_none_when_the_proposal_has_no_such_amount(session, client):
    row = CaseRow(case_ref="CASE-NODEM", container_no=None, state="OPEN")
    session.add(row)
    session.flush()
    prop = ProposalRow(case_id=row.id, facts=[], assumptions=[], actions=[], open_questions=[])
    session.add(prop)
    session.flush()
    out = client.get("/cases").json()[0]
    assert out["demurrage_accrued"] is None
