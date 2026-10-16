"""Audit append-only: a trigger rejects UPDATE, DELETE and TRUNCATE on audit_events; hashes
must be 64 lowercase hex characters; one global chain (prev_hash is unique, so no forks).

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_audit_events_hash_format",
        "audit_events",
        "data_hash ~ '^[0-9a-f]{64}$' AND prev_hash ~ '^[0-9a-f]{64}$' "
        "AND entry_hash ~ '^[0-9a-f]{64}$'",
    )
    op.create_unique_constraint("uq_audit_events_prev_hash", "audit_events", ["prev_hash"])
    op.execute(
        "CREATE FUNCTION audit_events_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'audit_events is append-only: % rejected', TG_OP; END $$"
    )
    # Statement level, so even an UPDATE or DELETE that matches no row is rejected.
    op.execute(
        "CREATE TRIGGER trg_audit_events_append_only "
        "BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_audit_events_append_only ON audit_events")
    op.execute("DROP FUNCTION audit_events_append_only()")
    op.drop_constraint("uq_audit_events_prev_hash", "audit_events")
    op.drop_constraint("ck_audit_events_hash_format", "audit_events")
