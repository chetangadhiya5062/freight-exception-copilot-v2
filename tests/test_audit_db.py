"""Audit hash chain on Postgres (throwaway `freight_test` database, see conftest.py).

Tamper tests disable the append-only trigger inside the rolled-back test transaction, edit
or delete rows as an attacker with table-owner rights would, and expect verify() to name
the first broken entry."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError, IntegrityError

from freight_exceptions.audit import GENESIS, canonical, sha256
from freight_exceptions.repositories import AUDIT_LOCK_KEY, AuditRepository, CaseRepository

T0 = datetime(2026, 10, 7, 9, 30, tzinfo=timezone.utc)


def _clock():
    ticks = iter(range(1000))
    return lambda: T0 + timedelta(seconds=next(ticks), microseconds=123)


@pytest.fixture
def case_id(session) -> int:
    return CaseRepository(session).add("CASE-A", "new").id


@pytest.fixture
def repo(session) -> AuditRepository:
    return AuditRepository(session, clock=_clock())


@pytest.fixture
def chain(session, repo, case_id) -> list[int]:
    """Three committed-in-transaction entries; returns their seq values."""
    rows = [
        repo.append(case_id, "document_audit", "reconciled", {"findings": 2}),
        repo.append(case_id, "settlement", "computed", {"mpf": Decimal("519.60")}),
        repo.append(case_id, "broker:L-123", "approval", {"ok": True, "items": ["a", "b"]}),
    ]
    return [r.seq for r in rows]


def _sql(session, stmt: str, **params):
    return session.execute(sa.text(stmt), params)


def _disable_trigger(session):
    _sql(session, "ALTER TABLE audit_events DISABLE TRIGGER trg_audit_events_append_only")


def test_empty_chain_verifies(repo):
    assert repo.verify() == (True, None)


def test_chain_verifies(repo, chain):
    assert repo.verify() == (True, None)


def test_first_entry_links_to_genesis_and_next_links_to_previous(session, repo, chain):
    rows = _sql(session, "SELECT prev_hash, entry_hash FROM audit_events ORDER BY seq").all()
    assert rows[0].prev_hash == GENESIS
    assert rows[1].prev_hash == rows[0].entry_hash
    assert rows[2].prev_hash == rows[1].entry_hash


def test_entry_hash_is_recomputable(session, case_id, chain):
    r = _sql(session, "SELECT * FROM audit_events ORDER BY seq LIMIT 1").one()
    assert r.data == {"findings": 2}
    assert r.data_hash == sha256(canonical({"findings": 2}))
    body = {
        "case_id": case_id,
        "ts": T0.replace(microsecond=123).isoformat(),
        "actor": "document_audit",
        "event": "reconciled",
        "data_hash": r.data_hash,
        "prev_hash": GENESIS,
    }
    assert r.entry_hash == sha256(canonical(body))


def test_decimal_is_stored_as_string(session, chain):
    data = _sql(session, "SELECT data FROM audit_events WHERE seq = :s", s=chain[1]).scalar_one()
    assert data == {"mpf": "519.60"}


def test_append_takes_advisory_lock(session, repo, case_id):
    repo.append(case_id, "a", "x", {})
    held = _sql(
        session,
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid() "
        "AND ((classid::bigint << 32) | objid::bigint) = :k",
        k=AUDIT_LOCK_KEY,
    ).scalar_one()
    assert held == 1


@pytest.mark.parametrize("data", [1.5, {"amount": 10.0}, {"items": [Decimal("1"), 2.0]}])
def test_float_in_data_rejected(repo, case_id, data):
    with pytest.raises(ValueError, match="float"):
        repo.append(case_id, "a", "x", data)


def test_naive_timestamp_rejected(session, case_id):
    repo = AuditRepository(session, clock=lambda: datetime(2026, 10, 7, 9, 30))
    with pytest.raises(ValueError, match="timezone"):
        repo.append(case_id, "a", "x", {})


@pytest.mark.parametrize(
    "stmt",
    [
        "UPDATE audit_events SET actor = 'mallory'",
        "UPDATE audit_events SET actor = 'mallory' WHERE false",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ],
)
def test_update_delete_truncate_rejected(session, chain, stmt):
    with pytest.raises(DBAPIError, match="audit_events is append-only"):
        _sql(session, stmt)


def test_forked_entry_rejected(session, case_id, chain):
    with pytest.raises(IntegrityError, match="uq_audit_events_prev_hash"):
        _sql(
            session,
            "INSERT INTO audit_events (case_id, ts, actor, event, data, data_hash, prev_hash, "
            "entry_hash) VALUES (:c, now(), 'a', 'x', '{}', :h, :p, :e)",
            c=case_id,
            h="a" * 64,
            p=GENESIS,
            e="b" * 64,
        )


@pytest.mark.parametrize("column", ["data_hash", "prev_hash", "entry_hash"])
@pytest.mark.parametrize("value", ["A" * 64, "a" * 63, "g" * 64])
def test_bad_hash_format_rejected(session, case_id, column, value):
    hashes = {"data_hash": "a" * 64, "prev_hash": "b" * 64, "entry_hash": "c" * 64}
    hashes[column] = value
    with pytest.raises(IntegrityError, match="ck_audit_events_hash_format"):
        _sql(
            session,
            "INSERT INTO audit_events (case_id, ts, actor, event, data, data_hash, prev_hash, "
            "entry_hash) VALUES (:c, now(), 'a', 'x', '{}', :data_hash, :prev_hash, :entry_hash)",
            c=case_id,
            **hashes,
        )


@pytest.mark.parametrize(
    "stmt",
    [
        'UPDATE audit_events SET data = \'{"mpf": "5.60"}\' WHERE seq = :s',
        "UPDATE audit_events SET actor = 'mallory' WHERE seq = :s",
        "UPDATE audit_events SET event = 'rejected' WHERE seq = :s",
        "UPDATE audit_events SET ts = ts + interval '1 second' WHERE seq = :s",
        "UPDATE audit_events SET data_hash = repeat('0', 64) WHERE seq = :s",
        "UPDATE audit_events SET prev_hash = repeat('0', 63) || '1' WHERE seq = :s",
        "UPDATE audit_events SET entry_hash = repeat('f', 64) WHERE seq = :s",
    ],
    ids=["data", "actor", "event", "ts", "data_hash", "prev_hash", "entry_hash"],
)
def test_tampered_middle_entry_detected(session, repo, chain, stmt):
    _disable_trigger(session)
    _sql(session, stmt, s=chain[1])
    assert repo.verify() == (False, chain[1])


def test_moved_to_other_case_detected(session, repo, chain):
    other = CaseRepository(session).add("CASE-B", "new").id
    _disable_trigger(session)
    _sql(session, "UPDATE audit_events SET case_id = :o WHERE seq = :s", o=other, s=chain[0])
    assert repo.verify() == (False, chain[0])


def test_data_edit_with_recomputed_data_hash_detected(session, repo, chain):
    forged = {"mpf": "5.60"}
    _disable_trigger(session)
    _sql(
        session,
        "UPDATE audit_events SET data = CAST(:d AS jsonb), data_hash = :h WHERE seq = :s",
        d=canonical(forged),
        h=sha256(canonical(forged)),
        s=chain[1],
    )
    assert repo.verify() == (False, chain[1])


def test_deleted_middle_entry_detected(session, repo, chain):
    _disable_trigger(session)
    _sql(session, "DELETE FROM audit_events WHERE seq = :s", s=chain[1])
    assert repo.verify() == (False, chain[2])


def test_deleted_first_entry_detected(session, repo, chain):
    _disable_trigger(session)
    _sql(session, "DELETE FROM audit_events WHERE seq = :s", s=chain[0])
    assert repo.verify() == (False, chain[1])


def test_swapped_entries_detected(session, repo, chain):
    cols = "case_id, ts, actor, event, data, data_hash, prev_hash, entry_hash"
    _disable_trigger(session)
    _sql(session, "CREATE TEMP TABLE moved ON COMMIT DROP AS SELECT * FROM audit_events")
    _sql(session, "DELETE FROM audit_events WHERE seq IN (:x, :y)", x=chain[1], y=chain[2])
    _sql(
        session,
        f"INSERT INTO audit_events (seq, {cols}) OVERRIDING SYSTEM VALUE "
        f"SELECT CASE seq WHEN :x THEN :y ELSE :x END, {cols} FROM moved WHERE seq IN (:x, :y)",
        x=chain[1],
        y=chain[2],
    )
    assert repo.verify() == (False, chain[1])


def test_append_after_tamper_still_reports_first_break(session, repo, case_id, chain):
    _disable_trigger(session)
    _sql(session, "UPDATE audit_events SET actor = 'mallory' WHERE seq = :s", s=chain[0])
    repo.append(case_id, "a", "x", {})
    assert repo.verify() == (False, chain[0])
