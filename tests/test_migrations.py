"""Migration tests. They run on the throwaway `freight_test` database from conftest.py,
never touching the dev data."""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy.exc import DBAPIError, IntegrityError

TABLES = {
    "cases",
    "documents",
    "extracted_fields",
    "findings",
    "proposals",
    "proposal_amounts",
    "approvals",
    "executions",
    "audit_events",
    "rates",
    "outbox",
    "trace_spans",
}


def _case(conn) -> int:
    return conn.execute(
        sa.text("INSERT INTO cases (case_ref, state) VALUES ('C1', 'new') RETURNING id")
    ).scalar_one()


def _proposal(conn) -> int:
    cid = _case(conn)
    return conn.execute(
        sa.text(
            "INSERT INTO proposals (case_id, facts, assumptions, actions, open_questions) "
            "VALUES (:c, '[]', '[]', '[]', '[]') RETURNING id"
        ),
        {"c": cid},
    ).scalar_one()


def _finding(conn, values: str, evidence: str = '["doc#p1[0,0,1,1]"]'):
    return conn.execute(
        sa.text(
            'INSERT INTO findings (case_id, rule_id, severity, message, "values", evidence) '
            "VALUES (:c, 'R', 'info', 'm', CAST(:v AS jsonb), CAST(:e AS jsonb)) RETURNING id"
        ),
        {"c": _case(conn), "v": values, "e": evidence},
    ).scalar_one()


def _rate(conn, code, start, end, value="0.003464"):
    conn.execute(
        sa.text(
            "INSERT INTO rates (code, value, valid_from, valid_to, source) "
            "VALUES (:c, :v, :f, :t, 'synthetic test')"
        ),
        {"c": code, "v": Decimal(value), "f": start, "t": end},
    )


def _rate_on(conn, code, on):
    return conn.execute(
        sa.text(
            "SELECT value FROM rates WHERE code = :c "
            "AND daterange(valid_from, valid_to, '[]') @> CAST(:d AS date)"
        ),
        {"c": code, "d": on},
    ).scalar_one_or_none()


def test_all_tables_exist(engine):
    assert TABLES <= set(sa.inspect(engine).get_table_names())


def test_every_surrogate_key_is_bigint_identity_always(conn):
    rows = conn.execute(
        sa.text(
            "SELECT table_name, column_name, data_type, is_identity, identity_generation "
            "FROM information_schema.columns WHERE table_schema = 'public' "
            "AND column_name IN ('id', 'seq')"
        )
    ).all()
    assert {r.table_name for r in rows} == TABLES
    for r in rows:
        assert (r.data_type, r.is_identity, r.identity_generation) == (
            "bigint",
            "YES",
            "ALWAYS",
        ), r.table_name


def test_explicit_id_is_rejected(conn):
    with pytest.raises(DBAPIError):
        conn.execute(sa.text("INSERT INTO cases (id, case_ref, state) VALUES (1, 'X', 'new')"))


def _approval(conn, pid: int, index: int = 0) -> int:
    return conn.execute(
        sa.text(
            "INSERT INTO approvals (proposal_id, action_index, approver, role, decision, "
            "payload_hash) VALUES (:p, :i, 'a', 'coordinator', 'approve', :h) RETURNING id"
        ),
        {"p": pid, "i": index, "h": "0" * 64},
    ).scalar_one()


_EXECUTION = sa.text(
    "INSERT INTO executions (approval_id, action_type, target_system, idempotency_key, "
    "payload_hash, status) VALUES (:a, 't', 's', :k, :h, 'pending')"
)


def test_duplicate_idempotency_key_rejected(conn):
    pid = _proposal(conn)
    first, second = _approval(conn, pid, 0), _approval(conn, pid, 1)
    conn.execute(_EXECUTION, {"a": first, "k": "key-1", "h": "0" * 64})
    with pytest.raises(IntegrityError, match="idempotency_key"):
        conn.execute(_EXECUTION, {"a": second, "k": "key-1", "h": "0" * 64})


def test_second_execution_of_one_approval_rejected(conn):
    aid = _approval(conn, _proposal(conn))
    conn.execute(_EXECUTION, {"a": aid, "k": "key-1", "h": "0" * 64})
    with pytest.raises(IntegrityError, match="uq_executions_approval_id"):
        conn.execute(_EXECUTION, {"a": aid, "k": "key-2", "h": "0" * 64})


def test_second_decision_on_one_action_rejected(conn):
    pid = _proposal(conn)
    _approval(conn, pid, 0)
    _approval(conn, pid, 1)
    with pytest.raises(IntegrityError, match="uq_approvals_proposal_action"):
        _approval(conn, pid, 0)


def test_finding_without_evidence_rejected(conn):
    with pytest.raises(IntegrityError, match="ck_findings_evidence"):
        _finding(conn, '{"a": "1"}', evidence="[]")


def test_finding_values_reject_json_numbers(conn):
    with pytest.raises(IntegrityError, match="ck_findings_values_no_numbers"):
        _finding(conn, '{"amount": 1234.56}')


@pytest.mark.parametrize("values", ['{"days": 5}', '{"outer": {"list": ["x", 2]}}'])
def test_finding_values_reject_nested_and_integer_numbers(conn, values):
    with pytest.raises(IntegrityError, match="ck_findings_values_no_numbers"):
        _finding(conn, values)


def test_finding_values_string_decimal_round_trips(conn):
    fid = _finding(conn, '{"amount": "1234.56"}')
    stored = conn.execute(
        sa.text('SELECT "values" FROM findings WHERE id = :i'), {"i": fid}
    ).scalar_one()
    assert stored == {"amount": "1234.56"}
    assert Decimal(stored["amount"]) == Decimal("1234.56")


def test_proposal_amount_round_trips_as_decimal(conn):
    pid = _proposal(conn)
    conn.execute(
        sa.text(
            "INSERT INTO proposal_amounts (proposal_id, label, amount, currency) "
            "VALUES (:p, 'mpf', 651.50, 'USD')"
        ),
        {"p": pid},
    )
    amount = conn.execute(sa.text("SELECT amount FROM proposal_amounts")).scalar_one()
    assert isinstance(amount, Decimal)
    assert amount == Decimal("651.50")


def test_proposal_amount_bad_currency_rejected(conn):
    pid = _proposal(conn)
    with pytest.raises(IntegrityError, match="ck_proposal_amounts_currency"):
        conn.execute(
            sa.text(
                "INSERT INTO proposal_amounts (proposal_id, label, amount, currency) "
                "VALUES (:p, 'x', 1, 'usd')"
            ),
            {"p": pid},
        )


def test_rates_columns_are_numeric(conn):
    types = dict(
        conn.execute(
            sa.text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name = 'rates' AND column_name IN ('value', 'minimum', 'maximum')"
            )
        ).all()
    )
    assert types == {"value": "numeric", "minimum": "numeric", "maximum": "numeric"}


def test_rate_one_day_window_accepted(conn):
    _rate(conn, "fee:T", date(2026, 5, 5), date(2026, 5, 5))
    assert _rate_on(conn, "fee:T", date(2026, 5, 5)) == Decimal("0.003464")


def test_rate_window_ending_before_start_rejected(conn):
    with pytest.raises(IntegrityError, match="ck_rates_window"):
        _rate(conn, "fee:T", date(2026, 5, 5), date(2026, 5, 4))


def test_rate_overlap_same_code_rejected(conn):
    _rate(conn, "fee:T", date(2026, 1, 1), date(2026, 6, 30))
    with pytest.raises(IntegrityError, match="ex_rates_no_overlap"):
        _rate(conn, "fee:T", date(2026, 6, 30), None)  # shares the inclusive last day


def test_rate_overlap_with_open_ended_rejected(conn):
    _rate(conn, "fee:T", date(2026, 1, 1), None)
    with pytest.raises(IntegrityError, match="ex_rates_no_overlap"):
        _rate(conn, "fee:T", date(2030, 1, 1), date(2030, 12, 31))


def test_rate_adjacent_windows_and_other_codes_accepted(conn):
    _rate(conn, "fee:T", date(2025, 10, 1), date(2026, 9, 30))
    _rate(conn, "fee:T", date(2026, 10, 1), None)
    _rate(conn, "fee:OTHER", date(2025, 10, 1), date(2026, 9, 30))


def test_rate_lookup_by_date(conn):
    _rate(conn, "fee:MPF", date(2025, 10, 1), date(2026, 9, 30), "0.003464")
    _rate(conn, "fee:MPF", date(2026, 10, 1), None, "0.004000")  # synthetic value
    assert _rate_on(conn, "fee:MPF", date(2026, 9, 30)) == Decimal("0.003464")
    assert _rate_on(conn, "fee:MPF", date(2026, 10, 1)) == Decimal("0.004000")
    assert _rate_on(conn, "fee:MPF", date(2030, 1, 1)) == Decimal("0.004000")
    assert _rate_on(conn, "fee:MPF", date(2025, 9, 30)) is None
    assert _rate_on(conn, "fee:NONE", date(2026, 1, 1)) is None


def test_downgrade_then_upgrade_again(test_url, engine, alembic_cfg):
    cfg = alembic_cfg
    engine.dispose()
    command.downgrade(cfg, "base")
    with sa.create_engine(test_url).connect() as c:
        left = set(sa.inspect(c).get_table_names())
    assert left == {"alembic_version"}
    command.upgrade(cfg, "head")
    with sa.create_engine(test_url).connect() as c:
        assert TABLES <= set(sa.inspect(c).get_table_names())


def _rate_origin(conn, code, origin, start, end, value="0.250000"):
    conn.execute(
        sa.text(
            "INSERT INTO rates (code, origin, value, valid_from, valid_to, source) "
            "VALUES (:c, :o, :v, :f, :t, 'synthetic test')"
        ),
        {"c": code, "o": origin, "v": Decimal(value), "f": start, "t": end},
    )


def test_rate_origin_column_is_nullable_text(conn):
    row = conn.execute(
        sa.text(
            "SELECT data_type, is_nullable FROM information_schema.columns "
            "WHERE table_name = 'rates' AND column_name = 'origin'"
        )
    ).one()
    assert tuple(row) == ("text", "YES")


@pytest.mark.parametrize("origin", ["cn", "CHN", ""])
def test_rate_origin_must_be_iso2(conn, origin):
    with pytest.raises(IntegrityError, match="ck_rates_origin"):
        _rate_origin(conn, "addl:T:8471", origin, date(2026, 1, 1), None)


def test_rate_overlap_different_origins_accepted(conn):
    _rate_origin(conn, "addl:T:8471", "CN", date(2026, 1, 1), None)
    _rate_origin(conn, "addl:T:8471", "VN", date(2026, 1, 1), None)
    _rate_origin(conn, "addl:T:8471", None, date(2026, 1, 1), None)


def test_rate_overlap_same_origin_rejected(conn):
    _rate_origin(conn, "addl:T:8471", "CN", date(2026, 1, 1), date(2026, 6, 30))
    with pytest.raises(IntegrityError, match="ex_rates_no_overlap"):
        _rate_origin(conn, "addl:T:8471", "CN", date(2026, 6, 30), None)


def test_rate_overlap_two_all_origin_rows_rejected(conn):
    _rate_origin(conn, "addl:T:8471", None, date(2026, 1, 1), None)
    with pytest.raises(IntegrityError, match="ex_rates_no_overlap"):
        _rate_origin(conn, "addl:T:8471", None, date(2027, 1, 1), None)


def test_downgrade_0002_then_upgrade_again(test_url, engine, alembic_cfg):
    engine.dispose()
    command.downgrade(alembic_cfg, "0001")
    with sa.create_engine(test_url).connect() as c:
        cols = {col["name"] for col in sa.inspect(c).get_columns("rates")}
    assert "origin" not in cols
    command.upgrade(alembic_cfg, "head")
    with sa.create_engine(test_url).connect() as c:
        cols = {col["name"] for col in sa.inspect(c).get_columns("rates")}
    assert "origin" in cols


def _audit_triggers(url) -> set[str]:
    with sa.create_engine(url).connect() as c:
        return set(
            c.execute(
                sa.text(
                    "SELECT tgname FROM pg_trigger "
                    "WHERE tgrelid = 'audit_events'::regclass AND NOT tgisinternal"
                )
            ).scalars()
        )


def test_audit_append_only_trigger_present_at_head(test_url, engine):
    assert _audit_triggers(test_url) == {"trg_audit_events_append_only"}


def test_downgrade_0003_then_upgrade_again(test_url, engine, alembic_cfg):
    engine.dispose()
    command.downgrade(alembic_cfg, "0002")
    assert _audit_triggers(test_url) == set()
    with sa.create_engine(test_url).connect() as c:
        uniques = {u["name"] for u in sa.inspect(c).get_unique_constraints("audit_events")}
        checks = {k["name"] for k in sa.inspect(c).get_check_constraints("audit_events")}
    assert "uq_audit_events_prev_hash" not in uniques
    assert "ck_audit_events_hash_format" not in checks
    command.upgrade(alembic_cfg, "head")
    assert _audit_triggers(test_url) == {"trg_audit_events_append_only"}


def _uniques(url, table) -> set[str]:
    with sa.create_engine(url).connect() as c:
        return {u["name"] for u in sa.inspect(c).get_unique_constraints(table)}


def test_0005_creates_the_vector_extension_and_embedding_tables(test_url, engine):
    with sa.create_engine(test_url).connect() as c:
        ext = c.execute(sa.text("SELECT extname FROM pg_extension WHERE extname = 'vector'"))
        assert ext.scalar_one() == "vector"
        insp = sa.inspect(c)
        for table, key in (("leaf_embeddings", "code"), ("query_embeddings", "ruling")):
            assert insp.get_pk_constraint(table)["constrained_columns"] == [key, "model_digest"]
            types = {col["name"]: str(col["type"]) for col in insp.get_columns(table)}
            assert types["embedding"] == "VECTOR(768)"


def test_embedding_dim_and_vector_length_are_enforced(conn):
    good = "[" + ",".join(["0"] * 767 + ["1"]) + "]"
    sql = sa.text(
        "INSERT INTO leaf_embeddings VALUES ('8471.60.1000', 'd', 'm', :dim, :sha, CAST(:v AS vector))"
    )
    conn.execute(sql, {"dim": 768, "sha": "0" * 64, "v": good})
    with pytest.raises(DBAPIError):
        with conn.begin_nested():
            conn.execute(sql, {"dim": 768, "sha": "0" * 64, "v": "[1,2,3]"})
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(
                sa.text(
                    "INSERT INTO leaf_embeddings VALUES ('x', 'd', 'm', 3, :sha, CAST(:v AS vector))"
                ),
                {"sha": "0" * 64, "v": good},
            )
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(sql, {"dim": 768, "sha": "1" * 64, "v": good})


def test_downgrade_0005_then_upgrade_again(test_url, engine, alembic_cfg):
    engine.dispose()
    command.downgrade(alembic_cfg, "0004")
    with sa.create_engine(test_url).connect() as c:
        names = set(sa.inspect(c).get_table_names())
    assert not {"leaf_embeddings", "query_embeddings"} & names
    command.upgrade(alembic_cfg, "head")
    with sa.create_engine(test_url).connect() as c:
        assert {"leaf_embeddings", "query_embeddings"} <= set(sa.inspect(c).get_table_names())


def test_downgrade_0004_then_upgrade_again(test_url, engine, alembic_cfg):
    engine.dispose()
    command.downgrade(alembic_cfg, "0003")
    assert "uq_approvals_proposal_action" not in _uniques(test_url, "approvals")
    assert "uq_executions_approval_id" not in _uniques(test_url, "executions")
    command.upgrade(alembic_cfg, "head")
    assert "uq_approvals_proposal_action" in _uniques(test_url, "approvals")
    assert "uq_executions_approval_id" in _uniques(test_url, "executions")


def _document(conn, case_id: int, doc_ref: str = "PL-1") -> None:
    conn.execute(
        sa.text(
            "INSERT INTO documents (case_id, doc_ref, doc_type, sha256) "
            "VALUES (:c, :r, 'packing_list', :s)"
        ),
        {"c": case_id, "r": doc_ref, "s": "0" * 64},
    )


def test_0006_document_ref_is_unique_per_case_not_globally(conn):
    first = _case(conn)
    second = conn.execute(
        sa.text("INSERT INTO cases (case_ref, state) VALUES ('C2', 'new') RETURNING id")
    ).scalar_one()
    _document(conn, first)
    _document(conn, second)  # the same scenario in another case
    with pytest.raises(IntegrityError, match="uq_documents_case_doc_ref"):
        with conn.begin_nested():
            _document(conn, first)


def test_downgrade_0006_then_upgrade_again(test_url, engine, alembic_cfg):
    engine.dispose()
    command.downgrade(alembic_cfg, "0005")
    names = _uniques(test_url, "documents")
    assert "uq_documents_case_doc_ref" not in names and "documents_doc_ref_key" in names
    command.upgrade(alembic_cfg, "head")
    names = _uniques(test_url, "documents")
    assert "uq_documents_case_doc_ref" in names and "documents_doc_ref_key" not in names


def _approval_columns(url) -> set[str]:
    with sa.create_engine(url).connect() as c:
        return {col["name"] for col in sa.inspect(c).get_columns("approvals")}


def test_0007_revoked_at_is_nullable_timestamptz(conn):
    row = conn.execute(
        sa.text(
            "SELECT data_type, is_nullable FROM information_schema.columns "
            "WHERE table_name = 'approvals' AND column_name = 'revoked_at'"
        )
    ).one()
    assert tuple(row) == ("timestamp with time zone", "YES")


def test_downgrade_0007_then_upgrade_again(test_url, engine, alembic_cfg):
    engine.dispose()
    assert "revoked_at" in _approval_columns(test_url)
    command.downgrade(alembic_cfg, "0006")
    assert "revoked_at" not in _approval_columns(test_url)
    command.upgrade(alembic_cfg, "head")
    assert "revoked_at" in _approval_columns(test_url)


def _span(conn, **over):
    row = {
        "trace": "t1",
        "span": "0001",
        "kind": "step",
        "status": "ok",
        "start": "2026-10-31T10:00:00Z",
        "end": "2026-10-31T10:00:01Z",
        "dur": 1000,
        **over,
    }
    conn.execute(
        sa.text(
            "INSERT INTO trace_spans (trace_id, span_id, case_ref, name, kind, started_at, "
            "ended_at, duration_us, status, attributes) VALUES (:trace, :span, 'C1', 'n', :kind, "
            "CAST(:start AS timestamptz), CAST(:end AS timestamptz), :dur, :status, '{}')"
        ),
        row,
    )


def test_0009_trace_span_round_trips_without_a_case_row(conn):
    _span(conn)
    assert conn.execute(sa.text("SELECT count(*) FROM trace_spans")).scalar_one() == 1


@pytest.mark.parametrize(
    "over",
    [
        {"kind": "other"},
        {"status": "done"},
        {"dur": -1},
        {"end": "2026-10-31T09:59:59Z"},
    ],
)
def test_0009_bad_span_rows_are_rejected(conn, over):
    with pytest.raises(IntegrityError):
        _span(conn, **over)


def test_0009_a_span_id_is_unique_within_a_trace_only(conn):
    _span(conn)
    _span(conn, trace="t2")
    with pytest.raises(IntegrityError):
        _span(conn)


def test_downgrade_0009_then_upgrade_again(test_url, engine, alembic_cfg):
    engine.dispose()
    command.downgrade(alembic_cfg, "0008")
    assert "trace_spans" not in sa.inspect(sa.create_engine(test_url)).get_table_names()
    command.upgrade(alembic_cfg, "head")
    assert "trace_spans" in sa.inspect(sa.create_engine(test_url)).get_table_names()
