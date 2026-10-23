"""Repository tests on the throwaway `freight_test` database (see conftest.py).

The equivalence tests load each rates file into the table and compare three lookups for
every code, on both sides of every window boundary, for every origin in the file plus none
and an unlisted one: RateTable.load(file), RateRepository.table() and RateRepository.lookup().
"""

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.exc import IntegrityError

from freight_exceptions.models import Finding
from freight_exceptions.orm import Base, RateRow
from freight_exceptions.rates import RateNotFound, RateTable
from freight_exceptions.repositories import CaseRepository, FindingRepository, RateRepository
from freight_exceptions.settlement import hmf, mpf

TESTS = Path(__file__).resolve().parent
RATE_FILES = {
    "data": TESTS.parent / "data" / "rates.json",
    "origins": TESTS / "fixtures" / "rates_origins.json",
}
UNLISTED_ORIGIN = "ZZ"


def _entries(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["rates"]


def _boundary_dates(entries: list[dict]) -> list[date]:
    out = set()
    for e in entries:
        for b in (e["valid_from"], e.get("valid_to")):
            if b:
                d = date.fromisoformat(b)
                out |= {d - timedelta(days=1), d, d + timedelta(days=1)}
    return sorted(out)


def _origins(entries: list[dict]) -> list:
    listed = {o for e in entries for o in e.get("applies_to_origins") or []}
    return [None, *sorted(listed), UNLISTED_ORIGIN]


def _lookup_cases():
    for name, path in RATE_FILES.items():
        entries = _entries(path)
        for code in sorted({e["key"] for e in entries}):
            mine = [e for e in entries if e["key"] == code]
            for on in _boundary_dates(mine):
                for origin in _origins(entries):
                    yield pytest.param(name, code, on, origin, id=f"{name}-{code}-{on}-{origin}")


def _addl_cases():
    for name, path in RATE_FILES.items():
        entries = _entries(path)
        addl = [e for e in entries if e["key"].startswith("addl:")]
        for prefix in sorted({e["key"].split(":", 2)[2] for e in addl}):
            hts10 = (prefix.replace(".", "") + "0000000000")[:10]
            for on in _boundary_dates(addl):
                for origin in _origins(entries):
                    yield pytest.param(name, hts10, on, origin, id=f"{name}-{hts10}-{on}-{origin}")


def _shape(entry) -> tuple:
    return (
        entry.key,
        entry.rate,
        entry.minimum,
        entry.maximum,
        entry.valid_from,
        entry.valid_to,
        entry.source,
        frozenset(entry.applies_to_origins or ()),
    )


def _outcome(fn, *args):
    try:
        return _shape(fn(*args))
    except RateNotFound as e:
        return ("RateNotFound", str(e))


@pytest.fixture
def loaded(session):
    """Returns (file table, repository) after importing the named rates file."""

    def load(name: str):
        repo = RateRepository(session)
        repo.import_json(RATE_FILES[name])
        return RateTable.load(RATE_FILES[name]), repo

    return load


def test_orm_metadata_matches_migrated_schema(engine):
    with engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c), Base.metadata)
    assert diff == []


def test_case_add_and_get(session):
    repo = CaseRepository(session)
    row = repo.add("CASE-1", "new", "ZXOU8849202")
    assert isinstance(row.id, int)
    got = repo.get("CASE-1")
    assert (got.id, got.state, got.container_no) == (row.id, "new", "ZXOU8849202")
    assert got.created_at is not None


def test_case_get_missing_returns_none(session):
    assert CaseRepository(session).get("NOPE") is None


def test_case_duplicate_ref_rejected(session):
    repo = CaseRepository(session)
    repo.add("CASE-1", "new")
    with pytest.raises(IntegrityError, match="cases_case_ref_key"):
        repo.add("CASE-1", "new")


def test_finding_round_trip_keeps_decimals_as_strings(session):
    case = CaseRepository(session).add("CASE-1", "new")
    repo = FindingRepository(session)
    f = Finding(
        rule_id="R-VALUE",
        severity="warning",
        message="invoice value differs",
        values={"amount": Decimal("1234.56"), "days": 5, "nested": [Decimal("0.10"), "x"]},
        evidence=["inv-1#p1[10, 20, 30, 40]"],
        hypothesis="currency mix-up",
    )
    repo.add(case.id, f)
    [back] = repo.list_for_case(case.id)
    assert back.values == {"amount": "1234.56", "days": "5", "nested": ["0.10", "x"]}
    assert Decimal(back.values["amount"]) == Decimal("1234.56")
    assert (back.rule_id, back.evidence, back.hypothesis) == (
        "R-VALUE",
        ["inv-1#p1[10, 20, 30, 40]"],
        "currency mix-up",
    )


def test_finding_with_float_rejected(session):
    case = CaseRepository(session).add("CASE-1", "new")
    f = Finding("R", "info", "m", {"amount": 1234.56}, ["doc#p1[0, 0, 1, 1]"])
    with pytest.raises(ValueError, match="float"):
        FindingRepository(session).add(case.id, f)


def test_finding_without_evidence_rejected(session):
    case = CaseRepository(session).add("CASE-1", "new")
    with pytest.raises(ValueError, match="no evidence"):
        FindingRepository(session).add(case.id, Finding("R", "info", "m", {}, []))


@pytest.mark.parametrize("name", sorted(RATE_FILES))
def test_import_json_loads_every_row(session, name):
    entries = _entries(RATE_FILES[name])
    expected = sum(max(1, len(e.get("applies_to_origins") or [])) for e in entries)
    assert RateRepository(session).import_json(RATE_FILES[name]) == expected
    assert session.scalar(sa.select(sa.func.count()).select_from(RateRow)) == expected


def test_import_json_data_file_has_five_rows(session):
    assert RateRepository(session).import_json(RATE_FILES["data"]) == 5


@pytest.mark.parametrize("name", sorted(RATE_FILES))
def test_table_has_same_entries_as_file(loaded, name):
    file_table, repo = loaded(name)
    assert sorted(map(_shape, repo.table().entries), key=repr) == sorted(
        map(_shape, file_table.entries), key=repr
    )


@pytest.mark.parametrize(("name", "code", "on", "origin"), list(_lookup_cases()))
def test_lookup_equivalent_to_rates_json(loaded, name, code, on, origin):
    file_table, repo = loaded(name)
    expected = _outcome(file_table.lookup, code, on, origin)
    assert _outcome(repo.table().lookup, code, on, origin) == expected
    assert _outcome(repo.lookup, code, on, origin) == expected


@pytest.mark.parametrize(("name", "hts10", "on", "origin"), list(_addl_cases()))
def test_additional_duties_equivalent_to_rates_json(loaded, name, hts10, on, origin):
    file_table, repo = loaded(name)
    expected = sorted(map(_shape, file_table.additional_duties(hts10, on, origin)), key=repr)
    got = sorted(map(_shape, repo.table().additional_duties(hts10, on, origin)), key=repr)
    assert got == expected


@pytest.mark.parametrize("on", [date(2026, 9, 30), date(2026, 10, 1)])
def test_settlement_fees_same_from_table(loaded, on):
    file_table, repo = loaded("data")
    db_table = repo.table()
    value = Decimal("98500.00")
    assert mpf(db_table, value, on) == mpf(file_table, value, on)
    assert hmf(db_table, value, on) == hmf(file_table, value, on)


def test_missing_rate_unknown_code_raises(loaded):
    _, repo = loaded("data")
    with pytest.raises(RateNotFound, match="No rate for 'fee:NONE'"):
        repo.lookup("fee:NONE", date(2026, 10, 1))


def test_missing_rate_before_first_window_raises(loaded):
    _, repo = loaded("data")
    with pytest.raises(RateNotFound, match="No rate for 'fee:MPF' on 2025-09-30"):
        repo.lookup("fee:MPF", date(2025, 9, 30))


def test_missing_rate_unlisted_origin_raises(loaded):
    _, repo = loaded("origins")
    with pytest.raises(RateNotFound, match="origin=ZZ"):
        repo.lookup("duty:9999.99.9999", date(2026, 4, 1), "ZZ")


def test_missing_rate_empty_table_raises(session):
    with pytest.raises(RateNotFound):
        RateRepository(session).lookup("fee:MPF", date(2026, 10, 1))


def test_ambiguous_rate_raises(loaded):
    _, repo = loaded("origins")
    with pytest.raises(RateNotFound, match="Ambiguous: 2 rates"):
        repo.lookup("addl:SYN:8471", date(2026, 5, 15), "CN")


def test_overlap_same_code_and_origin_rejected_on_import(session, tmp_path):
    rows = [
        {"key": "addl:SYN:1", "rate": "0.1", "applies_to_origins": ["CN"],
         "valid_from": "2026-01-01", "valid_to": "2026-06-30", "source": "synthetic test"},
        {"key": "addl:SYN:1", "rate": "0.2", "applies_to_origins": ["CN"],
         "valid_from": "2026-06-30", "valid_to": None, "source": "synthetic test"},
    ]  # fmt: skip
    path = tmp_path / "rates.json"
    path.write_text(json.dumps({"rates": rows}), encoding="utf-8")
    with pytest.raises(IntegrityError, match="ex_rates_no_overlap"):
        RateRepository(session).import_json(path)


def test_import_parses_unquoted_numbers_as_exact_decimal(session, tmp_path):
    path = tmp_path / "rates.json"
    path.write_text(
        '{"rates": [{"key": "fee:X", "rate": 0.1, "valid_from": "2026-01-01", "source": "t"}]}',
        encoding="utf-8",
    )
    RateRepository(session).import_json(path)
    assert RateRepository(session).lookup("fee:X", date(2026, 1, 1)).rate == Decimal("0.1")


@pytest.mark.parametrize(
    "ref",
    ["D#p1[0, 0, 0, 0]", "garbage", "D#p0[1, 2, 3, 4]", "D#p1[1,2,3,4]", "D#p1[9, 2, 3, 4]", ""],
)
def test_finding_with_a_malformed_evidence_ref_rejected(session, ref):
    case = CaseRepository(session).add("CASE-1", "new")
    with pytest.raises(ValueError, match="evidence reference"):
        FindingRepository(session).add(
            case.id, Finding("R", "info", "m", {}, ["D#p1[1, 2, 3, 4]", ref])
        )


def test_finding_with_a_tool_result_reference_accepted(session):
    case = CaseRepository(session).add("CASE-1", "new")
    ref = "tool:extract:PL-1#p1/gross_weight_kg"
    row = FindingRepository(session).add(case.id, Finding("R", "info", "m", {}, [ref]))
    assert row.evidence == [ref]


def _doc(**field_overrides):
    from freight_exceptions.models import Document

    field = {"page": 2, "value": "1840", "confidence": 0.95, "bbox": [10, 20, 90, 40]}
    field.update(field_overrides)
    doc = Document.from_json(
        {
            "doc_id": "PL-1",
            "doc_type": "packing_list",
            "extractor": "ollama:m@p/v1",
            "fields": {"gross_weight_kg": field},
        }
    )
    doc.source_sha256 = "a" * 64
    return doc


def test_document_repository_stores_the_document_and_its_fields(session):
    from freight_exceptions.orm import DocumentRow, ExtractedFieldRow
    from freight_exceptions.repositories import DocumentRepository

    case = CaseRepository(session).add("CASE-1", "new")
    row = DocumentRepository(session).add(case.id, _doc())
    stored = session.get(DocumentRow, row.id)
    assert (stored.case_id, stored.doc_ref, stored.doc_type, stored.sha256) == (
        case.id,
        "PL-1",
        "packing_list",
        "a" * 64,
    )
    [f] = session.scalars(
        sa.select(ExtractedFieldRow).where(ExtractedFieldRow.document_id == row.id)
    )
    assert (f.name, f.value, f.page, f.bbox, f.confidence, f.extractor) == (
        "gross_weight_kg",
        "1840",
        2,
        [10, 20, 90, 40],
        Decimal("0.950"),
        "ollama:m@p/v1",
    )


def test_a_field_without_a_box_is_stored_with_a_json_null_box(session):
    from freight_exceptions.orm import ExtractedFieldRow
    from freight_exceptions.repositories import DocumentRepository

    case = CaseRepository(session).add("CASE-1", "new")
    DocumentRepository(session).add(case.id, _doc(bbox=None))
    session.expire_all()
    [f] = session.scalars(sa.select(ExtractedFieldRow))
    assert f.bbox is None
    kind = session.execute(sa.text("SELECT jsonb_typeof(bbox) FROM extracted_fields")).scalar_one()
    assert kind == "null"


def test_a_document_without_a_file_hash_is_refused(session):
    from freight_exceptions.repositories import DocumentRepository

    case = CaseRepository(session).add("CASE-1", "new")
    doc = _doc()
    doc.source_sha256 = None
    with pytest.raises(ValueError, match="sha256"):
        DocumentRepository(session).add(case.id, doc)


def test_the_same_document_ref_in_two_cases_is_stored_twice(session):
    from freight_exceptions.repositories import DocumentRepository

    cases = CaseRepository(session)
    repo = DocumentRepository(session)
    repo.add(cases.add("CASE-1", "new").id, _doc())
    repo.add(cases.add("CASE-2", "new").id, _doc())
