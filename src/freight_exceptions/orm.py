"""SQLAlchemy ORM models. They mirror the hand-written migrations (0001-0009); a test compares
this metadata with the migrated database, so the two cannot drift apart silently."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


VECTOR_DIM = 768  # nomic-embed-text (ADR-025)


class Vector(sa.types.UserDefinedType):
    """pgvector's `vector(n)`, bound and read as its text form '[x, y, ...]' (ADR-025)."""

    cache_ok = True

    def __init__(self, dim: Optional[int] = None):
        self.dim = dim

    def get_col_spec(self, **kw: Any) -> str:
        return "VECTOR" if self.dim is None else f"VECTOR({self.dim})"


pg.base.ischema_names["vector"] = Vector  # so reflection (compare_metadata) knows the type


def _id() -> Mapped[int]:
    return mapped_column(sa.BigInteger, sa.Identity(always=True), primary_key=True)


def _fk(target: str) -> Mapped[int]:
    return mapped_column(sa.BigInteger, sa.ForeignKey(target), nullable=False)


def _created() -> Mapped[datetime]:
    return mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


class CaseRow(Base):
    __tablename__ = "cases"
    id: Mapped[int] = _id()
    case_ref: Mapped[str] = mapped_column(sa.Text, nullable=False, unique=True)
    container_no: Mapped[Optional[str]] = mapped_column(sa.Text)
    state: Mapped[str] = mapped_column(sa.Text, nullable=False)
    created_at: Mapped[datetime] = _created()


class DocumentRow(Base):
    __tablename__ = "documents"
    __table_args__ = (sa.UniqueConstraint("case_id", "doc_ref", name="uq_documents_case_doc_ref"),)
    id: Mapped[int] = _id()
    case_id: Mapped[int] = _fk("cases.id")
    doc_ref: Mapped[str] = mapped_column(sa.Text, nullable=False)
    doc_type: Mapped[str] = mapped_column(sa.Text, nullable=False)
    sha256: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    created_at: Mapped[datetime] = _created()


class ExtractedFieldRow(Base):
    __tablename__ = "extracted_fields"
    __table_args__ = (
        sa.UniqueConstraint("document_id", "name"),
        sa.CheckConstraint("page > 0", name="ck_extracted_fields_page"),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_extracted_fields_confidence"),
    )
    id: Mapped[int] = _id()
    document_id: Mapped[int] = _fk("documents.id")
    name: Mapped[str] = mapped_column(sa.Text, nullable=False)
    value: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    page: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    bbox: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(sa.Numeric(4, 3), nullable=False)
    extractor: Mapped[str] = mapped_column(sa.Text, nullable=False)


class FindingRow(Base):
    __tablename__ = "findings"
    __table_args__ = (
        sa.CheckConstraint(
            "severity IN ('info', 'warning', 'critical')", name="ck_findings_severity"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(evidence) = 'array' AND jsonb_array_length(evidence) > 0",
            name="ck_findings_evidence",
        ),
        sa.CheckConstraint(
            """NOT jsonb_path_exists("values", 'lax $.** ? (@.type() == "number")')""",
            name="ck_findings_values_no_numbers",
        ),
    )
    id: Mapped[int] = _id()
    case_id: Mapped[int] = _fk("cases.id")
    rule_id: Mapped[str] = mapped_column(sa.Text, nullable=False)
    severity: Mapped[str] = mapped_column(sa.Text, nullable=False)
    message: Mapped[str] = mapped_column(sa.Text, nullable=False)
    values: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    evidence: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    hypothesis: Mapped[Optional[str]] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = _created()


class ProposalRow(Base):
    __tablename__ = "proposals"
    id: Mapped[int] = _id()
    case_id: Mapped[int] = _fk("cases.id")
    facts: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    assumptions: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    actions: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    open_questions: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    created_at: Mapped[datetime] = _created()


class ProposalAmountRow(Base):
    __tablename__ = "proposal_amounts"
    __table_args__ = (
        sa.UniqueConstraint("proposal_id", "label"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_proposal_amounts_currency"),
    )
    id: Mapped[int] = _id()
    proposal_id: Mapped[int] = _fk("proposals.id")
    label: Mapped[str] = mapped_column(sa.Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(sa.CHAR(3), nullable=False)


class ApprovalRow(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        sa.CheckConstraint("decision IN ('approve', 'reject')", name="ck_approvals_decision"),
        sa.UniqueConstraint("proposal_id", "action_index", name="uq_approvals_proposal_action"),
    )
    id: Mapped[int] = _id()
    proposal_id: Mapped[int] = _fk("proposals.id")
    action_index: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    approver: Mapped[str] = mapped_column(sa.Text, nullable=False)
    role: Mapped[str] = mapped_column(sa.Text, nullable=False)
    decision: Mapped[str] = mapped_column(sa.Text, nullable=False)
    payload_hash: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    licence_id: Mapped[Optional[str]] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = _created()
    revoked_at: Mapped[Optional[datetime]] = mapped_column(sa.DateTime(timezone=True))


class ExecutionRow(Base):
    __tablename__ = "executions"
    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('pending', 'applied', 'failed', 'unknown')", name="ck_executions_status"
        ),
        sa.UniqueConstraint("approval_id", name="uq_executions_approval_id"),
    )
    id: Mapped[int] = _id()
    approval_id: Mapped[int] = _fk("approvals.id")
    action_type: Mapped[str] = mapped_column(sa.Text, nullable=False)
    target_system: Mapped[str] = mapped_column(sa.Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(sa.Text, nullable=False, unique=True)
    payload_hash: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    status: Mapped[str] = mapped_column(sa.Text, nullable=False)
    result: Mapped[Optional[Any]] = mapped_column(pg.JSONB)
    created_at: Mapped[datetime] = _created()


class OutboxRow(Base):
    __tablename__ = "outbox"
    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('pending', 'done', 'failed', 'unknown')", name="ck_outbox_status"
        ),
        sa.UniqueConstraint("approval_id", name="uq_outbox_approval_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_outbox_idempotency_key"),
    )
    id: Mapped[int] = _id()
    approval_id: Mapped[int] = _fk("approvals.id")
    case_id: Mapped[int] = _fk("cases.id")
    idempotency_key: Mapped[str] = mapped_column(sa.Text, nullable=False)
    payload_hash: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    status: Mapped[str] = mapped_column(sa.Text, nullable=False)
    created_at: Mapped[datetime] = _created()
    done_at: Mapped[Optional[datetime]] = mapped_column(sa.DateTime(timezone=True))


class TargetWriteRow(Base):
    __tablename__ = "target_writes"
    __table_args__ = (sa.CheckConstraint("receipts >= 1", name="ck_target_writes_receipts"),)
    idempotency_key: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    tool: Mapped[str] = mapped_column(sa.Text, nullable=False)
    payload: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    ref: Mapped[str] = mapped_column(sa.Text, nullable=False)
    receipts: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    created_at: Mapped[datetime] = _created()


class TraceSpanRow(Base):
    """One span of a case's trace (M18.1, ADR-043). Not the audit log: spans hold wall times."""

    __tablename__ = "trace_spans"
    __table_args__ = (
        sa.CheckConstraint("kind IN ('run', 'step', 'tool', 'model')", name="ck_trace_spans_kind"),
        sa.CheckConstraint(
            "status IN ('ok', 'error', 'interrupted')", name="ck_trace_spans_status"
        ),
        sa.CheckConstraint(
            "duration_us >= 0 AND ended_at >= started_at", name="ck_trace_spans_times"
        ),
        sa.UniqueConstraint("trace_id", "span_id", name="uq_trace_spans_trace_span"),
        sa.Index("ix_trace_spans_case_ref", "case_ref"),
    )
    id: Mapped[int] = _id()
    trace_id: Mapped[str] = mapped_column(sa.Text, nullable=False)
    span_id: Mapped[str] = mapped_column(sa.Text, nullable=False)
    parent_id: Mapped[Optional[str]] = mapped_column(sa.Text)
    case_ref: Mapped[str] = mapped_column(sa.Text, nullable=False)
    name: Mapped[str] = mapped_column(sa.Text, nullable=False)
    kind: Mapped[str] = mapped_column(sa.Text, nullable=False)
    started_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    duration_us: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(sa.Text, nullable=False)
    attributes: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)


class AuditEventRow(Base):
    __tablename__ = "audit_events"
    # Append-only is enforced by trg_audit_events_append_only (0003), not by the ORM.
    __table_args__ = (
        sa.CheckConstraint(
            "data_hash ~ '^[0-9a-f]{64}$' AND prev_hash ~ '^[0-9a-f]{64}$' "
            "AND entry_hash ~ '^[0-9a-f]{64}$'",
            name="ck_audit_events_hash_format",
        ),
        sa.UniqueConstraint("prev_hash", name="uq_audit_events_prev_hash"),
    )
    seq: Mapped[int] = _id()
    case_id: Mapped[int] = _fk("cases.id")
    ts: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    actor: Mapped[str] = mapped_column(sa.Text, nullable=False)
    event: Mapped[str] = mapped_column(sa.Text, nullable=False)
    data: Mapped[Any] = mapped_column(pg.JSONB, nullable=False)
    data_hash: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    prev_hash: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False, unique=True)


class RateRow(Base):
    __tablename__ = "rates"
    __table_args__ = (
        sa.CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="ck_rates_window"),
        sa.CheckConstraint(
            "minimum IS NULL OR maximum IS NULL OR minimum <= maximum", name="ck_rates_min_max"
        ),
        sa.CheckConstraint("origin IS NULL OR origin ~ '^[A-Z]{2}$'", name="ck_rates_origin"),
        pg.ExcludeConstraint(
            ("code", "="),
            (sa.text("coalesce(origin, '')"), "="),
            (sa.text("daterange(valid_from, valid_to, '[]')"), "&&"),
            using="gist",
            name="ex_rates_no_overlap",
        ),
    )
    id: Mapped[int] = _id()
    code: Mapped[str] = mapped_column(sa.Text, nullable=False)
    value: Mapped[Decimal] = mapped_column(sa.Numeric(12, 6), nullable=False)
    minimum: Mapped[Optional[Decimal]] = mapped_column(sa.Numeric(14, 2))
    maximum: Mapped[Optional[Decimal]] = mapped_column(sa.Numeric(14, 2))
    currency: Mapped[str] = mapped_column(sa.CHAR(3), nullable=False, server_default="USD")
    valid_from: Mapped[date] = mapped_column(sa.Date, nullable=False)
    valid_to: Mapped[Optional[date]] = mapped_column(sa.Date)  # inclusive; NULL = open-ended
    source: Mapped[str] = mapped_column(sa.Text, nullable=False)
    origin: Mapped[Optional[str]] = mapped_column(sa.Text)  # NULL = all origins


class LeafEmbeddingRow(Base):
    __tablename__ = "leaf_embeddings"
    __table_args__ = (sa.CheckConstraint(f"dim = {VECTOR_DIM}", name="ck_leaf_embeddings_dim"),)
    code: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    model_digest: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    model: Mapped[str] = mapped_column(sa.Text, nullable=False)
    dim: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    text_sha256: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    embedding: Mapped[str] = mapped_column(Vector(VECTOR_DIM), nullable=False)


class QueryEmbeddingRow(Base):
    __tablename__ = "query_embeddings"
    __table_args__ = (sa.CheckConstraint(f"dim = {VECTOR_DIM}", name="ck_query_embeddings_dim"),)
    ruling: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    model_digest: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    model: Mapped[str] = mapped_column(sa.Text, nullable=False)
    dim: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    text_sha256: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    embedding: Mapped[str] = mapped_column(Vector(VECTOR_DIM), nullable=False)
