"""M17.1: the demo seed (ADR-042). Cases go through the same deterministic path as POST /cases;
no model, no Temporal workflow."""

import json
from pathlib import Path

import pytest
import sqlalchemy as sa

from freight_exceptions import demo_seed
from freight_exceptions.api import EXCEPTION_TYPE, _payload_hash
from freight_exceptions.demo_seed import DEMO_CASES, DataHashMismatch, ensure_data, seed
from freight_exceptions.orm import AuditEventRow, CaseRow, ProposalAmountRow, ProposalRow
from freight_exceptions.repositories import CaseRepository, RateRepository
from tests.test_api import BODY, _client

GOLDEN = {"mpf": "519.60", "hmf": "187.50", "demurrage_accrued": "1000.00"}
STATES = {
    "DEMO-0001": "AWAITING_APPROVAL",
    "DEMO-0002": "AWAITING_APPROVAL",
    "DEMO-0003": "AWAITING_APPROVAL",
    "DEMO-0004": "AWAITING_APPROVAL",
    "DEMO-0005": "WAITING_DOCS",
}


@pytest.fixture
def rated(session, data_dir):
    RateRepository(session).import_json(data_dir / "rates.json")
    return session


def _counts(session) -> dict[str, int]:
    return {
        t.name: session.scalar(sa.select(sa.func.count()).select_from(t))
        for t in (CaseRow.__table__, ProposalRow.__table__, AuditEventRow.__table__)
    }


def _synthetic(data_dir: Path) -> Path:
    path = data_dir / "synthetic" / "v1"
    if not (path / "bundle_0001").is_dir():
        pytest.skip("data/synthetic/v1 not generated (make data)")
    return path


def test_seed_creates_the_five_demo_cases(rated, data_dir):
    created = seed(rated, data_dir, _synthetic(data_dir))
    assert created == list(STATES)
    rows = {r.case_ref: r.state for r in rated.scalars(sa.select(CaseRow))}
    assert rows == STATES


def test_demo_case_list_is_the_documented_one():
    assert [c.case_ref for c in DEMO_CASES] == list(STATES)
    assert [c.folder for c in DEMO_CASES] == [
        "scenario_zxou8849202",
        "bundle_0001",
        "bundle_0004",
        "bundle_0005",
        "bundle_0014",
    ]


def test_second_seed_creates_nothing_and_changes_no_rows(rated, data_dir):
    syn = _synthetic(data_dir)
    seed(rated, data_dir, syn)
    before = _counts(rated)
    assert seed(rated, data_dir, syn) == []
    assert _counts(rated) == before


def test_partly_seeded_database_gets_only_the_missing_cases(rated, data_dir):
    CaseRepository(rated).add("DEMO-0003", "AWAITING_APPROVAL")
    created = seed(rated, data_dir, _synthetic(data_dir))
    assert created == ["DEMO-0001", "DEMO-0002", "DEMO-0004", "DEMO-0005"]


def test_golden_demo_case_equals_post_cases(rated, data_dir):
    """Same facts, assumptions, actions and payload hashes as the API path, so the golden
    amounts (mpf 519.60, hmf 187.50, demurrage 1000.00) cannot drift."""
    seed(rated, data_dir, _synthetic(data_dir))
    resp = _client(rated, data_dir).post("/cases", json=BODY)
    assert resp.status_code == 201

    def proposal(ref: str) -> ProposalRow:
        return rated.scalars(
            sa.select(ProposalRow)
            .join(CaseRow, CaseRow.id == ProposalRow.case_id)
            .where(CaseRow.case_ref == ref)
        ).one()

    demo, api = proposal("DEMO-0001"), proposal("CASE-0001")
    assert demo.facts == api.facts
    assert demo.assumptions == api.assumptions
    assert demo.actions == api.actions
    assert demo.open_questions == api.open_questions
    assert [_payload_hash(a) for a in demo.actions] == [_payload_hash(a) for a in api.actions]

    def amounts(ref: str) -> dict[str, str]:
        rows = rated.execute(
            sa.select(ProposalAmountRow.label, ProposalAmountRow.amount)
            .join(ProposalRow, ProposalRow.id == ProposalAmountRow.proposal_id)
            .join(CaseRow, CaseRow.id == ProposalRow.case_id)
            .where(CaseRow.case_ref == ref)
        )
        return {label: str(amount) for label, amount in rows}

    assert amounts("DEMO-0001") == amounts("CASE-0001")
    assert {k: v for k, v in amounts("DEMO-0001").items() if k in GOLDEN} == GOLDEN


def test_exception_type_is_the_apis(rated, data_dir):
    assert demo_seed.EXCEPTION_TYPE == EXCEPTION_TYPE


def test_state_mismatch_raises_and_stores_nothing(rated, data_dir, tmp_path):
    syn = tmp_path / "v1"
    for c in DEMO_CASES[1:]:
        src = _synthetic(data_dir) / c.folder
        dst = syn / c.folder
        dst.mkdir(parents=True)
        for p in src.rglob("*"):
            target = dst / p.relative_to(src)
            if p.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.write_bytes(p.read_bytes())
    truth = syn / "bundle_0001" / "ground_truth.json"
    data = json.loads(truth.read_text(encoding="utf-8"))
    data["expected_state"] = "RESOLVED"
    truth.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="DEMO-0002.*AWAITING_APPROVAL.*RESOLVED"):
        seed(rated, data_dir, syn)
    # DEMO-0001 was built before the failure, but the caller never committed it
    rated.rollback()


def test_missing_bundle_folder_fails_loudly(rated, data_dir, tmp_path):
    with pytest.raises(FileNotFoundError):
        seed(rated, data_dir, tmp_path / "nothing-here")


# ---- ensure_data: the generated set is checked against the repository's hash -----------------


def _fake_generate(content: str):
    def generate(out, seed, count):
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "MANIFEST.sha256").write_text(content, encoding="utf-8")
        generate.calls.append((seed, count))
        return demo_seed.manifest_hash(out)

    generate.calls = []
    return generate


def _hash_of(tmp_path: Path, content: str) -> str:
    probe = tmp_path / "probe"
    probe.mkdir(exist_ok=True)
    (probe / "MANIFEST.sha256").write_text(content, encoding="utf-8")
    return demo_seed.manifest_hash(probe)


def test_ensure_data_skips_when_the_hash_matches(tmp_path, monkeypatch):
    out = tmp_path / "v1"
    out.mkdir()
    (out / "MANIFEST.sha256").write_text("same", encoding="utf-8")
    expect = tmp_path / "v1.sha256"
    expect.write_text(_hash_of(tmp_path, "same") + "  data/synthetic/v1\n", encoding="utf-8")
    gen = _fake_generate("same")
    monkeypatch.setattr(demo_seed, "generate", gen)
    assert ensure_data(out, expect) == "present"
    assert gen.calls == []


def test_ensure_data_generates_when_missing_and_checks_the_hash(tmp_path, monkeypatch):
    out = tmp_path / "v1"
    expect = tmp_path / "v1.sha256"
    expect.write_text(_hash_of(tmp_path, "same") + "  data/synthetic/v1\n", encoding="utf-8")
    gen = _fake_generate("same")
    monkeypatch.setattr(demo_seed, "generate", gen)
    assert ensure_data(out, expect) == "generated"
    assert gen.calls == [(42, 200)]


def test_ensure_data_raises_with_both_hashes_and_does_not_touch_the_expected_file(
    tmp_path, monkeypatch
):
    out = tmp_path / "v1"
    expect = tmp_path / "v1.sha256"
    want = _hash_of(tmp_path, "expected")
    expect.write_text(want + "  data/synthetic/v1\n", encoding="utf-8")
    got = _hash_of(tmp_path, "different")
    monkeypatch.setattr(demo_seed, "generate", _fake_generate("different"))
    with pytest.raises(DataHashMismatch) as err:
        ensure_data(out, expect)
    assert want in str(err.value) and got in str(err.value)
    assert expect.read_text(encoding="utf-8") == want + "  data/synthetic/v1\n"


def test_stale_folder_with_another_hash_is_regenerated_then_checked(tmp_path, monkeypatch):
    out = tmp_path / "v1"
    out.mkdir()
    (out / "MANIFEST.sha256").write_text("stale", encoding="utf-8")
    expect = tmp_path / "v1.sha256"
    expect.write_text(_hash_of(tmp_path, "fresh") + "\n", encoding="utf-8")
    gen = _fake_generate("fresh")
    monkeypatch.setattr(demo_seed, "generate", gen)
    assert ensure_data(out, expect) == "generated"
    assert len(gen.calls) == 1
