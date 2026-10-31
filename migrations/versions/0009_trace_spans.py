"""Trace spans (M18.1, ADR-043).

`trace_spans`: one row per span of a case's trace (workflow step, tool call, model call). It is
not the audit log: spans hold wall times and durations that differ on every run. `case_ref` is
text without a foreign key, because agent-path cases are not stored in `cases`.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trace_spans",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("trace_id", sa.Text, nullable=False),
        sa.Column("span_id", sa.Text, nullable=False),
        sa.Column("parent_id", sa.Text),
        sa.Column("case_ref", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_us", sa.BigInteger, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("attributes", pg.JSONB, nullable=False),
        sa.CheckConstraint("kind IN ('run', 'step', 'tool', 'model')", name="ck_trace_spans_kind"),
        sa.CheckConstraint(
            "status IN ('ok', 'error', 'interrupted')", name="ck_trace_spans_status"
        ),
        sa.CheckConstraint(
            "duration_us >= 0 AND ended_at >= started_at", name="ck_trace_spans_times"
        ),
        sa.UniqueConstraint("trace_id", "span_id", name="uq_trace_spans_trace_span"),
    )
    op.create_index("ix_trace_spans_case_ref", "trace_spans", ["case_ref"])


def downgrade() -> None:
    op.drop_index("ix_trace_spans_case_ref", table_name="trace_spans")
    op.drop_table("trace_spans")
