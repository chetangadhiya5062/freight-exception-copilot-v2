"""M15.2: migration 0008 (outbox, target_writes) and the durable mock target (B8, ADR-038).

The target keeps its writes in Postgres and commits in its own session, so a write survives the
death of the caller and is visible to a new process."""

import uuid

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from freight_exceptions.audit import canonical, sha256
from freight_exceptions.case_execute import DurableTarget
from freight_exceptions.workflow import MockToolServer, target_matches

PAYLOAD = {"container_no": "ZXOU8849202", "status": "HOLD_UNDER_RESOLUTION"}


def key() -> str:
    return uuid.uuid4().hex[:32]


# ------------------------------------------------------------ migration 0008


def _columns(url, table) -> dict[str, str]:
    with sa.create_engine(url).connect() as c:
        return {col["name"]: str(col["type"]) for col in sa.inspect(c).get_columns(table)}


def test_0008_columns(test_url, engine):
    engine.dispose()
    assert set(_columns(test_url, "outbox")) == {
        "id",
        "approval_id",
        "case_id",
        "idempotency_key",
        "payload_hash",
        "status",
        "created_at",
        "done_at",
    }
    assert set(_columns(test_url, "target_writes")) == {
        "idempotency_key",
        "tool",
        "payload",
        "ref",
        "receipts",
        "created_at",
    }


def _approval(conn) -> tuple[int, int]:
    case_id = conn.execute(
        sa.text("INSERT INTO cases (case_ref, state) VALUES (:r, 'new') RETURNING id"),
        {"r": f"C-{uuid.uuid4().hex[:8]}"},
    ).scalar_one()
    prop = conn.execute(
        sa.text(
            "INSERT INTO proposals (case_id, facts, assumptions, actions, open_questions) "
            "VALUES (:c, '[]', '[]', '[]', '[]') RETURNING id"
        ),
        {"c": case_id},
    ).scalar_one()
    appr = conn.execute(
        sa.text(
            "INSERT INTO approvals (proposal_id, action_index, approver, role, decision, "
            "payload_hash) VALUES (:p, 0, 'a', 'coordinator', 'approve', :h) RETURNING id"
        ),
        {"p": prop, "h": "a" * 64},
    ).scalar_one()
    return case_id, appr


def _outbox(conn, case_id, appr, k, status="pending"):
    conn.execute(
        sa.text(
            "INSERT INTO outbox (approval_id, case_id, idempotency_key, payload_hash, status) "
            "VALUES (:a, :c, :k, :h, :s)"
        ),
        {"a": appr, "c": case_id, "k": k, "h": "a" * 64, "s": status},
    )


def test_outbox_one_row_per_approval_and_per_key(conn):
    case_id, appr = _approval(conn)
    _outbox(conn, case_id, appr, "k1")
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            _outbox(conn, case_id, appr, "k2")
    case2, appr2 = _approval(conn)
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            _outbox(conn, case2, appr2, "k1")


def test_outbox_status_is_checked(conn):
    case_id, appr = _approval(conn)
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            _outbox(conn, case_id, appr, "k1", status="sent")
    for i, s in enumerate(("pending", "done", "failed", "unknown")):
        case_id, appr = _approval(conn)
        _outbox(conn, case_id, appr, f"ok{i}", status=s)


def test_outbox_needs_a_real_approval(conn):
    case_id, _ = _approval(conn)
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            _outbox(conn, case_id, 99999999, "k1")


def test_downgrade_0008_then_upgrade_again(test_url, engine, alembic_cfg):
    engine.dispose()
    assert _columns(test_url, "outbox")
    command.downgrade(alembic_cfg, "0007")
    names = sa.inspect(sa.create_engine(test_url)).get_table_names()
    assert "outbox" not in names and "target_writes" not in names
    command.upgrade(alembic_cfg, "head")
    assert _columns(test_url, "target_writes")


# ------------------------------------------------------------ DurableTarget


def test_first_write_is_applied_and_stored(race_engine):
    t, k = DurableTarget(lambda: race_engine), key()
    assert t.status(k) is None
    r = t.execute("update_erp_status", PAYLOAD, k)
    assert r["status"] == "applied"
    found = t.status(k)
    assert found["ref"] == r["ref"] and found["payload"] == PAYLOAD
    assert found["action_type"] == "update_erp_status"


def test_same_key_is_not_applied_twice_but_counts_the_receipt(race_engine):
    t, k = DurableTarget(lambda: race_engine), key()
    first = t.execute("update_erp_status", PAYLOAD, k)
    second = t.execute("update_erp_status", {"status": "OTHER"}, k)
    assert second == {"status": "already_applied", "ref": first["ref"]}
    assert t.status(k)["payload"] == PAYLOAD  # the first payload stays
    assert t.receipts(k) == 2
    with race_engine.connect() as c:
        n = c.scalar(
            sa.text("select count(*) from target_writes where idempotency_key = :k"), {"k": k}
        )
    assert n == 1


def test_a_new_target_object_sees_the_write(race_engine):
    k = key()
    DurableTarget(lambda: race_engine).execute("update_erp_status", PAYLOAD, k)
    other = DurableTarget(lambda: sa.create_engine(race_engine.url))
    assert other.status(k)["payload"] == PAYLOAD


def test_receipts_of_unknown_key_is_zero(race_engine):
    assert DurableTarget(lambda: race_engine).receipts(key()) == 0


def test_two_keys_get_two_refs(race_engine):
    t = DurableTarget(lambda: race_engine)
    a, b = (
        t.execute("update_erp_status", PAYLOAD, key()),
        t.execute("update_erp_status", PAYLOAD, key()),
    )
    assert a["ref"] != b["ref"]


def test_write_is_committed_independently_of_the_callers_session(race_engine):
    t, k = DurableTarget(lambda: race_engine), key()
    with Session(race_engine) as caller:
        caller.execute(sa.text("select 1"))
        t.execute("update_erp_status", PAYLOAD, k)
        caller.rollback()
    assert t.status(k) is not None


# ------------------------------------------------------------ target_matches (verify helper)


@pytest.mark.parametrize("make", [lambda e: DurableTarget(lambda: e), lambda e: MockToolServer()])
def test_target_matches_compares_the_stored_payload_hash(race_engine, make):
    t, k = make(race_engine), key()
    approved = sha256(canonical(PAYLOAD))
    assert not target_matches(t, k, approved)  # not there
    t.execute("update_erp_status", PAYLOAD, k)
    assert target_matches(t, k, approved)
    assert not target_matches(t, k, sha256(canonical({**PAYLOAD, "status": "RELEASED"})))
