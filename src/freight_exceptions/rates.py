"""Effective-dated rate table. Rates are legal facts with validity windows -
they are looked up by (key, date), never recalled by a model.

A missing rate raises RateNotFound: the calculation stops rather than guessing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional


class RateNotFound(LookupError):
    pass


@dataclass(frozen=True)
class RateEntry:
    key: str  # e.g. "duty:8471.50.0150", "fee:MPF", "addl:EXAMPLE"
    rate: Decimal  # ad valorem fraction, e.g. 0.003464
    valid_from: date
    valid_to: Optional[date]  # inclusive; None = open-ended
    minimum: Optional[Decimal] = None
    maximum: Optional[Decimal] = None
    applies_to_origins: Optional[tuple] = None  # None = all origins
    source: str = ""

    def covers(self, on: date, origin: Optional[str] = None) -> bool:
        if on < self.valid_from:
            return False
        if self.valid_to is not None and on > self.valid_to:
            return False
        if self.applies_to_origins is not None and origin not in self.applies_to_origins:
            return False
        return True


def _d(x) -> Optional[Decimal]:
    return None if x is None else Decimal(str(x))


def _date(x) -> Optional[date]:
    return None if x is None else date.fromisoformat(x)


class RateTable:
    def __init__(self, entries: list[RateEntry]):
        self.entries = entries

    @staticmethod
    def load(path: str | Path) -> "RateTable":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        entries = []
        for r in raw["rates"]:
            entries.append(
                RateEntry(
                    key=r["key"],
                    rate=Decimal(str(r["rate"])),
                    valid_from=_date(r["valid_from"]),
                    valid_to=_date(r.get("valid_to")),
                    minimum=_d(r.get("minimum")),
                    maximum=_d(r.get("maximum")),
                    applies_to_origins=tuple(r["applies_to_origins"])
                    if r.get("applies_to_origins")
                    else None,
                    source=r.get("source", ""),
                )
            )
        return RateTable(entries)

    def lookup(self, key: str, on: date, origin: Optional[str] = None) -> RateEntry:
        matches = [e for e in self.entries if e.key == key and e.covers(on, origin)]
        if not matches:
            raise RateNotFound(f"No rate for {key!r} on {on.isoformat()} (origin={origin})")
        if len(matches) > 1:
            raise RateNotFound(f"Ambiguous: {len(matches)} rates for {key!r} on {on.isoformat()}")
        return matches[0]

    def additional_duties(self, hts10: str, on: date, origin: str) -> list[RateEntry]:
        """Chapter-99-style additional duties keyed as 'addl:<program>:<hts prefix>'."""
        out = []
        for e in self.entries:
            if not e.key.startswith("addl:"):
                continue
            _, _program, prefix = e.key.split(":", 2)
            if hts10.replace(".", "").startswith(prefix.replace(".", "")) and e.covers(on, origin):
                out.append(e)
        return out
