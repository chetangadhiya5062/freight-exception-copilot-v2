"""Initial schema: cases to audit_events, and effective-dated rates.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = [
    "rates",
    "audit_events",
    "executions",
    "approvals",
    "proposal_amounts",
    "proposals",
    "findings",
    "extracted_fields",
    "documents",
    "cases",
]


def _id(name: str = "id") -> sa.Column:
    return sa.Column(name, sa.BigInteger, sa.Identity(always=True), primary_key=True)


def _fk(name: str, target: str) -> sa.Column:
    return sa.Column(name, sa.BigInteger, sa.ForeignKey(target), nullable=False)


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    op.create_table(
        "cases",
        _id(),
        sa.Column("case_ref", sa.Text, nullable=False, unique=True),
        sa.Column("container_no", sa.Text),
        sa.Column("state", sa.Text, nullable=False),
        _created(),
    )
    op.create_table(
        "documents",
        _id(),
        _fk("case_id", "cases.id"),
        sa.Column("doc_ref", sa.Text, nullable=False, unique=True),
        sa.Column("doc_type", sa.Text, nullable=False),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        _created(),
    )
    op.create_table(
        "extracted_fields",
        _id(),
        _fk("document_id", "documents.id"),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("value", pg.JSONB, nullable=False),
        sa.Column("page", sa.Integer, nullable=False),
        sa.Column("bbox", pg.JSONB, nullable=False),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("extractor", sa.Text, nullable=False),
        sa.UniqueConstraint("document_id", "name"),
        sa.CheckConstraint("page > 0", name="ck_extracted_fields_page"),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_extracted_fields_confidence"),
    )
    op.create_table(
        "findings",
        _id(),
        _fk("case_id", "cases.id"),
        sa.Column("rule_id", sa.Text, nullable=False),
        sa.Column("severity", sa.Text, nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("values", pg.JSONB, nullable=False),
        sa.Column("evidence", pg.JSONB, nullable=False),
        sa.Column("hypothesis", sa.Text),
        _created(),
        sa.CheckConstraint(
            "severity IN ('info', 'warning', 'critical')", name="ck_findings_severity"
        ),
        # Rule 2: a finding without evidence is a bug.
        sa.CheckConstraint(
            "jsonb_typeof(evidence) = 'array' AND jsonb_array_length(evidence) > 0",
            name="ck_findings_evidence",
        ),
        # Rule 1: no JSON numbers in "values"; every number is a string. "values" is quoted
        # because VALUES is a reserved word.
        sa.CheckConstraint(
            """NOT jsonb_path_exists("values", 'lax $.** ? (@.type() == "number")')""",
            name="ck_findings_values_no_numbers",
        ),
    )
    op.create_table(
        "proposals",
        _id(),
        _fk("case_id", "cases.id"),
        sa.Column("facts", pg.JSONB, nullable=False),
        sa.Column("assumptions", pg.JSONB, nullable=False),
        sa.Column("actions", pg.JSONB, nullable=False),
        sa.Column("open_questions", pg.JSONB, nullable=False),
        _created(),
    )
    op.create_table(
        "proposal_amounts",
        _id(),
        _fk("proposal_id", "proposals.id"),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.UniqueConstraint("proposal_id", "label"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_proposal_amounts_currency"),
    )
    op.create_table(
        "approvals",
        _id(),
        _fk("proposal_id", "proposals.id"),
        sa.Column("action_index", sa.Integer, nullable=False),
        sa.Column("approver", sa.Text, nullable=False),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("decision", sa.Text, nullable=False),
        sa.Column("payload_hash", sa.CHAR(64), nullable=False),
        sa.Column("licence_id", sa.Text),
        _created(),
        sa.CheckConstraint("decision IN ('approve', 'reject')", name="ck_approvals_decision"),
    )
    op.create_table(
        "executions",
        _id(),
        _fk("approval_id", "approvals.id"),
        sa.Column("action_type", sa.Text, nullable=False),
        sa.Column("target_system", sa.Text, nullable=False),
        sa.Column("idempotency_key", sa.Text, nullable=False, unique=True),
        sa.Column("payload_hash", sa.CHAR(64), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("result", pg.JSONB),
        _created(),
        sa.CheckConstraint(
            "status IN ('pending', 'applied', 'failed', 'unknown')", name="ck_executions_status"
        ),
    )
    op.create_table(
        "audit_events",
        _id("seq"),
        _fk("case_id", "cases.id"),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.Text, nullable=False),
        sa.Column("event", sa.Text, nullable=False),
        sa.Column("data", pg.JSONB, nullable=False),
        sa.Column("data_hash", sa.CHAR(64), nullable=False),
        sa.Column("prev_hash", sa.CHAR(64), nullable=False),
        sa.Column("entry_hash", sa.CHAR(64), nullable=False, unique=True),
    )
    op.create_table(
        "rates",
        _id(),
        sa.Column("code", sa.Text, nullable=False),
        sa.Column("value", sa.Numeric(12, 6), nullable=False),
        sa.Column("minimum", sa.Numeric(14, 2)),
        sa.Column("maximum", sa.Numeric(14, 2)),
        sa.Column("currency", sa.CHAR(3), nullable=False, server_default="USD"),
        sa.Column("valid_from", sa.Date, nullable=False),
        sa.Column("valid_to", sa.Date),
        sa.Column("source", sa.Text, nullable=False),
        # valid_to is the inclusive last day (as in rates.py); NULL means open-ended.
        sa.CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="ck_rates_window"),
        sa.CheckConstraint(
            "minimum IS NULL OR maximum IS NULL OR minimum <= maximum", name="ck_rates_min_max"
        ),
        pg.ExcludeConstraint(
            ("code", "="),
            (sa.text("daterange(valid_from, valid_to, '[]')"), "&&"),
            using="gist",
            name="ex_rates_no_overlap",
        ),
    )


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
    op.execute("DROP EXTENSION IF EXISTS btree_gist")
