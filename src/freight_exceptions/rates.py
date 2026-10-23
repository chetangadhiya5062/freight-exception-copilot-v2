"""Effective-dated rate table. Rates are legal facts with validity windows -
they are looked up by (key, date), never recalled by a model.

A missing rate raises RateNotFound: the calculation stops rather than guessing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

_ADDL_KEY = re.compile(r"addl:([A-Za-z0-9_]+):([0-9.]+)")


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


def hts10(code: str) -> str:
    """The 10-digit rate-key form NNNN.NN.NNNN of a declared code; anything else is no rate."""
    digits = re.sub(r"[\s.]", "", str(code))
    if not re.fullmatch(r"\d{10}", digits):
        raise RateNotFound(f"Declared HTS {code!r} is not a 10-digit code")
    return f"{digits[:4]}.{digits[4:6]}.{digits[6:]}"


def _d(x) -> Optional[Decimal]:
    return None if x is None else Decimal(str(x))


def _date(x) -> Optional[date]:
    return None if x is None else date.fromisoformat(x)


class RateTable:
    def __init__(self, entries: list[RateEntry]):
        self.entries = entries

    @staticmethod
    def load(path: str | Path) -> "RateTable":
        raw = json.loads(Path(path).read_text(encoding="utf-8"), parse_float=Decimal)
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
        by_programme: dict[str, list[RateEntry]] = {}
        for e in self.entries:
            if not e.key.startswith("addl:"):
                continue
            m = _ADDL_KEY.fullmatch(e.key)
            if m is None:
                raise RateNotFound(
                    f"Bad additional-duty key {e.key!r}: need addl:<programme>:<hts prefix>"
                )
            programme, prefix = m.groups()
            if hts10.replace(".", "").startswith(prefix.replace(".", "")) and e.covers(on, origin):
                by_programme.setdefault(programme, []).append(e)
        out = []
        for programme, rows in by_programme.items():
            specific = [e for e in rows if e.applies_to_origins is not None]
            chosen = specific or rows  # a row for the origin beats an all-origins row
            if len(chosen) > 1:
                raise RateNotFound(
                    f"Ambiguous: {len(chosen)} additional-duty rows for programme {programme!r} "
                    f"on {on.isoformat()} (origin={origin})"
                )
            out += chosen
        return out
