"""Repositories over the ORM models. Callers own the session and the transaction.

Rates come from the `rates` table with the same rules as rates.py: a missing or ambiguous
rate raises RateNotFound, never a fallback value. A rate with N origins is stored as N rows
(origin NULL = all origins) and regrouped into one RateEntry when read.

The audit log is one global hash chain in `audit_events`; the database rejects UPDATE,
DELETE and TRUNCATE (migration 0003), and verify() detects edits made around that."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Optional

import sqlalchemy as sa
from sqlalchemy.orm import Session

from .audit import GENESIS, canonical, sha256
from .models import Document, Finding, Proposal, valid_ref
from .orm import (
    ApprovalRow,
    AuditEventRow,
    CaseRow,
    DocumentRow,
    ExecutionRow,
    ExtractedFieldRow,
    FindingRow,
    ProposalAmountRow,
    ProposalRow,
    RateRow,
)
from .rates import RateEntry, RateNotFound, RateTable


class CaseRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, case_ref: str, state: str, container_no: Optional[str] = None) -> CaseRow:
        row = CaseRow(case_ref=case_ref, state=state, container_no=container_no)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, case_ref: str) -> Optional[CaseRow]:
        return self.session.scalars(sa.select(CaseRow).where(CaseRow.case_ref == case_ref)).first()

    def list(self, limit: int) -> list[CaseRow]:
        """Newest first."""
        return list(
            self.session.scalars(
                sa.select(CaseRow)
                .order_by(CaseRow.created_at.desc(), CaseRow.id.desc())
                .limit(limit)
            )
        )


def _no_numbers(obj: Any) -> Any:
    """Rule 1: numbers in findings.values are stored as strings; a float is a bug."""
    if isinstance(obj, bool) or obj is None or isinstance(obj, str):
        return obj
    if isinstance(obj, float):
        raise ValueError(f"float in finding values: {obj!r}; use Decimal")
    if isinstance(obj, (Decimal, int)):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): _no_numbers(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_no_numbers(v) for v in obj]
    raise ValueError(f"unsupported type in finding values: {type(obj).__name__}")


class DocumentRepository:
    """Stores a document and its extracted fields, so a finding's evidence reference points at
    rows that exist. A field without a trusted box is stored with a JSON null box."""

    def __init__(self, session: Session):
        self.session = session

    def add(self, case_id: int, doc: Document) -> DocumentRow:
        if not doc.source_sha256:
            raise ValueError(f"document {doc.doc_id!r} has no sha256 of its source file")
        row = DocumentRow(
            case_id=case_id, doc_ref=doc.doc_id, doc_type=doc.doc_type, sha256=doc.source_sha256
        )
        self.session.add(row)
        self.session.flush()
        for f in doc.fields.values():
            ev = f.evidence
            self.session.add(
                ExtractedFieldRow(
                    document_id=row.id,
                    name=f.name,
                    value=_no_numbers(f.value),
                    page=ev.page,
                    bbox=sa.JSON.NULL if ev.bbox is None else list(ev.bbox),
                    confidence=Decimal(str(ev.confidence)),
                    extractor=ev.extractor,
                )
            )
        self.session.flush()
        return row

    def pages_for_case(self, case_id: int) -> list[dict[str, Any]]:
        """The stored documents as extraction pages (the shape review_route.route reads)."""
        docs = self.session.scalars(
            sa.select(DocumentRow).where(DocumentRow.case_id == case_id).order_by(DocumentRow.id)
        ).all()
        pages = []
        for d in docs:
            fields = self.session.scalars(
                sa.select(ExtractedFieldRow)
                .where(ExtractedFieldRow.document_id == d.id)
                .order_by(ExtractedFieldRow.id)
            )
            pages.append(
                {
                    "doc_id": d.doc_ref,
                    "doc_type": d.doc_type,
                    "valid": True,
                    "fields": {
                        f.name: {
                            "value": f.value,
                            "page": f.page,
                            "bbox": f.bbox,
                            "confidence": f.confidence,
                        }
                        for f in fields
                    },
                }
            )
        return pages


class FindingRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, case_id: int, finding: Finding) -> FindingRow:
        if not finding.evidence:
            raise ValueError(f"finding {finding.rule_id!r} has no evidence")
        for ref in finding.evidence:
            if not valid_ref(ref):
                raise ValueError(
                    f"finding {finding.rule_id!r} has a malformed evidence reference: {ref!r}"
                )
        row = FindingRow(
            case_id=case_id,
            rule_id=finding.rule_id,
            severity=finding.severity,
            message=finding.message,
            values=_no_numbers(finding.values),
            evidence=list(finding.evidence),
            hypothesis=finding.hypothesis,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def list_for_case(self, case_id: int) -> list[Finding]:
        rows = self.session.scalars(
            sa.select(FindingRow).where(FindingRow.case_id == case_id).order_by(FindingRow.id)
        )
        return [
            Finding(
                rule_id=r.rule_id,
                severity=r.severity,
                message=r.message,
                values=r.values,
                evidence=list(r.evidence),
                hypothesis=r.hypothesis,
            )
            for r in rows
        ]


CENT = Decimal("0.01")


class ProposalRepository:
    """Each action is stored with the hash of its payload as stored, so the hash an approver
    sees is the hash of the exact JSON the execution will send."""

    def __init__(self, session: Session):
        self.session = session

    def add(self, case_id: int, proposal: Proposal, currency: str = "USD") -> ProposalRow:
        actions = []
        for a in proposal.actions:
            _reject_floats(a.payload)
            payload = json.loads(canonical(a.payload))
            actions.append(
                {
                    "action_type": a.action_type,
                    "target_system": a.target_system,
                    "payload": payload,
                    "payload_hash": sha256(canonical(payload)),
                    "risk": a.risk,
                    "required_role": a.required_role,
                    "rationale": a.rationale,
                }
            )
        row = ProposalRow(
            case_id=case_id,
            facts=list(proposal.facts),
            assumptions=list(proposal.assumptions),
            actions=actions,
            open_questions=list(proposal.open_questions),
        )
        self.session.add(row)
        self.session.flush()
        for label, amount in proposal.money_at_risk.items():
            if not isinstance(amount, Decimal):
                raise ValueError(f"amount {label!r} is {type(amount).__name__}; use Decimal")
            if amount != amount.quantize(CENT):
                raise ValueError(f"amount {label!r} = {amount} has more than 2 decimal places")
            self.session.add(
                ProposalAmountRow(proposal_id=row.id, label=label, amount=amount, currency=currency)
            )
        self.session.flush()
        return row

    def latest(self, case_id: int) -> Optional[ProposalRow]:
        return self.session.scalars(
            sa.select(ProposalRow)
            .where(ProposalRow.case_id == case_id)
            .order_by(ProposalRow.id.desc())
            .limit(1)
        ).first()

    def amounts(self, proposal_id: int) -> dict[str, Decimal]:
        rows = self.session.scalars(
            sa.select(ProposalAmountRow)
            .where(ProposalAmountRow.proposal_id == proposal_id)
            .order_by(ProposalAmountRow.id)
        )
        return {r.label: r.amount for r in rows}


class ApprovalRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, proposal_id: int, action_index: int, **fields: Any) -> ApprovalRow:
        row = ApprovalRow(proposal_id=proposal_id, action_index=action_index, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, proposal_id: int, action_index: int) -> Optional[ApprovalRow]:
        return self.session.scalars(
            sa.select(ApprovalRow).where(
                ApprovalRow.proposal_id == proposal_id, ApprovalRow.action_index == action_index
            )
        ).first()

    def revoke(
        self, approval_id: int, actor: str, clock: Optional[Callable[[], datetime]] = None
    ) -> ApprovalRow:
        """Revocation is final. An approval that was executed, already revoked or rejected
        cannot be revoked; the refusal is an ApprovalError and changes nothing."""
        from .workflow import ApprovalError

        row = self.session.get(ApprovalRow, approval_id)
        if row is None:
            raise ApprovalError(f"unknown approval {approval_id}")
        if row.decision != "approve":
            raise ApprovalError(f"approval {approval_id} is {row.decision}, nothing to revoke")
        if row.revoked_at is not None:
            raise ApprovalError(f"approval {approval_id} is already revoked")
        if ExecutionRepository(self.session).for_approval(approval_id) is not None:
            raise ApprovalError(f"approval {approval_id} was already executed")
        now = (clock or (lambda: datetime.now(timezone.utc)))()
        row.revoked_at = now
        case_id = self.session.get(ProposalRow, row.proposal_id).case_id
        AuditRepository(self.session, clock).append(
            case_id, actor, "approval_revoked", {"approval_id": approval_id}
        )
        self.session.flush()
        return row

    def list_for_proposal(self, proposal_id: int) -> list[ApprovalRow]:
        return list(
            self.session.scalars(
                sa.select(ApprovalRow)
                .where(ApprovalRow.proposal_id == proposal_id)
                .order_by(ApprovalRow.action_index)
            )
        )


class ExecutionRepository:
    def __init__(self, session: Session):
        self.session = session

    def by_key(self, key: str) -> Optional[ExecutionRow]:
        return self.session.scalars(
            sa.select(ExecutionRow).where(ExecutionRow.idempotency_key == key)
        ).first()

    def for_approval(self, approval_id: int) -> Optional[ExecutionRow]:
        return self.session.scalars(
            sa.select(ExecutionRow).where(ExecutionRow.approval_id == approval_id)
        ).first()

    def add_pending(
        self, approval_id: int, action_type: str, target_system: str, key: str, payload_hash: str
    ) -> ExecutionRow:
        row = ExecutionRow(
            approval_id=approval_id,
            action_type=action_type,
            target_system=target_system,
            idempotency_key=key,
            payload_hash=payload_hash,
            status="pending",
        )
        self.session.add(row)
        self.session.flush()
        return row


def _dec(x: Any) -> Optional[Decimal]:
    return None if x is None else Decimal(str(x))


def _group_key(r: RateRow) -> tuple:
    return (r.code, r.value, r.minimum, r.maximum, r.valid_from, r.valid_to, r.source)


def _entry(rows: list[RateRow]) -> RateEntry:
    first = rows[0]
    origins = sorted(r.origin for r in rows if r.origin is not None)
    return RateEntry(
        key=first.code,
        rate=first.value,
        valid_from=first.valid_from,
        valid_to=first.valid_to,
        minimum=first.minimum,
        maximum=first.maximum,
        applies_to_origins=tuple(origins) if origins else None,
        source=first.source,
    )


class RateRepository:
    def __init__(self, session: Session):
        self.session = session

    def import_json(self, path: str | Path) -> int:
        """Insert every entry of a rates.json file; returns the number of rows written."""
        raw = json.loads(Path(path).read_text(encoding="utf-8"), parse_float=Decimal)
        rows = []
        for r in raw["rates"]:
            origins = r.get("applies_to_origins") or [None]
            for origin in origins:
                rows.append(
                    RateRow(
                        code=r["key"],
                        value=_dec(r["rate"]),
                        minimum=_dec(r.get("minimum")),
                        maximum=_dec(r.get("maximum")),
                        valid_from=date.fromisoformat(r["valid_from"]),
                        valid_to=date.fromisoformat(r["valid_to"]) if r.get("valid_to") else None,
                        source=r.get("source", ""),
                        origin=origin,
                    )
                )
        self.session.add_all(rows)
        self.session.flush()
        return len(rows)

    def lookup(self, code: str, on: date, origin: Optional[str] = None) -> RateEntry:
        covers = sa.and_(
            RateRow.code == code,
            RateRow.valid_from <= on,
            sa.or_(RateRow.valid_to.is_(None), RateRow.valid_to >= on),
            RateRow.origin.is_(None)
            if origin is None
            else sa.or_(RateRow.origin.is_(None), RateRow.origin == origin),
        )
        matches = list(self.session.scalars(sa.select(RateRow).where(covers)))
        if not matches:
            raise RateNotFound(f"No rate for {code!r} on {on.isoformat()} (origin={origin})")
        if len(matches) > 1:
            raise RateNotFound(f"Ambiguous: {len(matches)} rates for {code!r} on {on.isoformat()}")
        return _entry(self._siblings(matches[0]))

    def _siblings(self, row: RateRow) -> list[RateRow]:
        """All rows of the same JSON entry: identical except for origin."""
        if row.origin is None:
            return [row]
        same = sa.and_(
            *(c.is_not_distinct_from(v) for c, v in zip(_GROUP_COLS, _group_key(row), strict=True)),
            RateRow.origin.is_not(None),
        )
        return list(self.session.scalars(sa.select(RateRow).where(same)))

    def table(self) -> RateTable:
        groups: dict[tuple, list[RateRow]] = defaultdict(list)
        for r in self.session.scalars(sa.select(RateRow).order_by(RateRow.id)):
            groups[(*_group_key(r), r.origin is None)].append(r)
        return RateTable([_entry(rows) for rows in groups.values()])


_GROUP_COLS = (
    RateRow.code,
    RateRow.value,
    RateRow.minimum,
    RateRow.maximum,
    RateRow.valid_from,
    RateRow.valid_to,
    RateRow.source,
)


AUDIT_LOCK_KEY = 0x41554454  # pg_advisory_xact_lock key that serialises audit appends


def _reject_floats(obj: Any) -> None:
    """A float would not survive the jsonb round trip byte for byte, and money is never float."""
    if isinstance(obj, float):
        raise ValueError(f"float in audit data: {obj!r}; use Decimal")
    if isinstance(obj, dict):
        for v in obj.values():
            _reject_floats(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _reject_floats(v)


def _entry_hash(case_id: int, ts: datetime, actor: str, event: str, data_hash: str, prev: str):
    """seq is assigned by the database, so it is not hashed; order is fixed by prev_hash."""
    body = {
        "case_id": case_id,
        "ts": ts.astimezone(timezone.utc).isoformat(),
        "actor": actor,
        "event": event,
        "data_hash": data_hash,
        "prev_hash": prev,
    }
    return sha256(canonical(body))


class AuditRepository:
    def __init__(self, session: Session, clock: Optional[Callable[[], datetime]] = None):
        self.session = session
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def append(self, case_id: int, actor: str, event: str, data: Any) -> AuditEventRow:
        _reject_floats(data)
        ts = self.clock()
        if ts.tzinfo is None:
            raise ValueError("audit timestamp has no timezone")
        # Held until the transaction ends, so two appenders cannot read the same last hash.
        self.session.execute(sa.select(sa.func.pg_advisory_xact_lock(AUDIT_LOCK_KEY)))
        prev = self.session.scalars(
            sa.select(AuditEventRow.entry_hash).order_by(AuditEventRow.seq.desc()).limit(1)
        ).first()
        prev = prev or GENESIS
        text = canonical(data)
        data_hash = sha256(text)
        row = AuditEventRow(
            case_id=case_id,
            ts=ts,
            actor=actor,
            event=event,
            data=json.loads(text),
            data_hash=data_hash,
            prev_hash=prev,
            entry_hash=_entry_hash(case_id, ts, actor, event, data_hash, prev),
        )
        self.session.add(row)
        self.session.flush()
        return row

    def verify(self) -> tuple[bool, Optional[int]]:
        """Walk the chain in seq order; returns (True, None) or (False, first bad seq).
        Reads plain rows, not ORM objects, so cached objects cannot hide an edit."""
        prev = GENESIS
        t = AuditEventRow.__table__
        for r in self.session.execute(sa.select(t).order_by(t.c.seq)):
            expect = _entry_hash(r.case_id, r.ts, r.actor, r.event, r.data_hash, r.prev_hash)
            if (
                r.prev_hash != prev
                or r.data_hash != sha256(canonical(r.data))
                or r.entry_hash != expect
            ):
                return False, r.seq
            prev = r.entry_hash
        return True, None
