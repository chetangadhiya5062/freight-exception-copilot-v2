"""Outbox and the durable mock target (M15.2, ADR-038).

`outbox`: one row per approved action, written in the transaction that decides to execute.
`target_writes`: the mock target's own store, so verification reads Postgres, not process memory.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "outbox",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("approval_id", sa.BigInteger, sa.ForeignKey("approvals.id"), nullable=False),
        sa.Column("case_id", sa.BigInteger, sa.ForeignKey("cases.id"), nullable=False),
        sa.Column("idempotency_key", sa.Text, nullable=False),
        sa.Column("payload_hash", sa.CHAR(64), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("done_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('pending', 'done', 'failed', 'unknown')", name="ck_outbox_status"
        ),
        sa.UniqueConstraint("approval_id", name="uq_outbox_approval_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_outbox_idempotency_key"),
    )
    op.create_table(
        "target_writes",
        sa.Column("idempotency_key", sa.Text, primary_key=True),
        sa.Column("tool", sa.Text, nullable=False),
        sa.Column("payload", pg.JSONB, nullable=False),
        sa.Column("ref", sa.Text, nullable=False),
        sa.Column("receipts", sa.Integer, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("receipts >= 1", name="ck_target_writes_receipts"),
    )


def downgrade() -> None:
    op.drop_table("target_writes")
    op.drop_table("outbox")
