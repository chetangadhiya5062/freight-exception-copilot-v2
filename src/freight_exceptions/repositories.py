"""Repositories over the ORM models. Callers own the session and the transaction.

Rates come from the `rates` table with the same rules as rates.py: a missing or ambiguous
rate raises RateNotFound, never a fallback value. A rate with N origins is stored as N rows
(origin NULL = all origins) and regrouped into one RateEntry when read."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy.orm import Session

from .models import Finding
from .orm import CaseRow, FindingRow, RateRow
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


class FindingRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, case_id: int, finding: Finding) -> FindingRow:
        if not finding.evidence:
            raise ValueError(f"finding {finding.rule_id!r} has no evidence")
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
