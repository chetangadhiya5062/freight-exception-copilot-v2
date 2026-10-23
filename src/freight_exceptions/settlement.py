"""Deterministic settlement math: duties, CBP user fees, free time and demurrage.

All money is Decimal and rounded half-up to cents. No floats, no model output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Iterable, Optional

from .rates import RateEntry, RateNotFound, RateTable, hts10

CENT = Decimal("0.01")


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


# optional USD / US$ / $ prefix, digits plain or grouped in threes, at most 2 decimals
_MONEY = re.compile(
    r"(?:USD|US\$|\$)?\s*(?P<num>(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?)", re.IGNORECASE
)


def parse_money(text: str) -> Decimal:
    """A printed amount as Decimal. Anything that is not clearly an amount raises ValueError."""
    m = _MONEY.fullmatch(str(text).strip())
    if m is None:
        raise ValueError(f"not a money amount: {text!r}")
    return Decimal(m.group("num").replace(",", ""))


# ---------------------------------------------------------------- duties & fees


@dataclass
class DutyResult:
    hts: str
    entered_value: Decimal
    base_rate: Decimal
    base_duty: Decimal
    additional: list[tuple[str, Decimal, Decimal]]  # (key, rate, amount)
    total_duty: Decimal
    rates_used: list[RateEntry] = field(default_factory=list)  # base row first, then additional


def duty(
    table: RateTable, declared_hts: str, entered_value: Decimal, entry_date: date, origin: str
) -> DutyResult:
    code = hts10(declared_hts)
    base = table.lookup(f"duty:{code}", entry_date, origin=None)
    rows = table.additional_duties(code, entry_date, origin)
    base_amt = money(entered_value * base.rate)
    addl = [(e.key, e.rate, money(entered_value * e.rate)) for e in rows]
    total = base_amt + sum((a[2] for a in addl), Decimal("0"))
    return DutyResult(code, entered_value, base.rate, base_amt, addl, money(total), [base, *rows])


def mpf(table: RateTable, entered_value: Decimal, entry_date: date) -> Decimal:
    """Merchandise Processing Fee for a formal entry, clamped to the fiscal-year min/max."""
    e = table.lookup("fee:MPF", entry_date)
    amount = money(entered_value * e.rate)
    if e.minimum is not None:
        amount = max(amount, e.minimum)
    if e.maximum is not None:
        amount = min(amount, e.maximum)
    return money(amount)


def hmf(table: RateTable, entered_value: Decimal, entry_date: date) -> Decimal:
    """Harbor Maintenance Fee (ocean port arrivals)."""
    return money(entered_value * table.lookup("fee:HMF", entry_date).rate)


# ---------------------------------------------------------------- free time & D&D


@dataclass(frozen=True)
class Tier:
    from_day: int  # 1-based chargeable day
    to_day: Optional[int]  # inclusive; None = open-ended
    rate_per_day: Decimal


class FreeTimeStart(str, Enum):
    DAY_AFTER_DISCHARGE = "day_after_discharge"
    DISCHARGE_DAY = "discharge_day"


@dataclass
class FreeTimeRule:
    free_days: int
    tiers: list[Tier]
    starts: FreeTimeStart  # a contract term: no default
    exclude_weekends: bool = False
    holidays: frozenset = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        try:
            self.starts = FreeTimeStart(self.starts)
        except ValueError:
            raise ValueError(
                f"starts must be one of {[m.value for m in FreeTimeStart]}, got {self.starts!r}"
            ) from None
        if self.free_days < 0:
            raise ValueError(f"free_days must be 0 or more, got {self.free_days}")

    @staticmethod
    def from_json(obj: dict) -> "FreeTimeRule":
        for key in ("starts", "exclude_weekends"):  # contract terms: never defaulted
            if key not in obj:
                raise ValueError(f"free_time is missing {key!r}")
        return FreeTimeRule(
            free_days=int(obj["free_days"]),
            tiers=[
                Tier(t["from_day"], t.get("to_day"), Decimal(str(t["rate_per_day"])))
                for t in obj["tiers"]
            ],
            starts=obj["starts"],
            exclude_weekends=bool(obj["exclude_weekends"]),
            holidays=frozenset(date.fromisoformat(h) for h in obj.get("holidays", [])),
        )

    def _counts(self, d: date) -> bool:
        if self.exclude_weekends and d.weekday() >= 5:
            return False
        return d not in self.holidays


@dataclass
class DemurrageResult:
    last_free_day: date
    chargeable_days: int
    breakdown: list[tuple[date, Decimal]]
    total: Decimal
    next_day_rate: Optional[Decimal]  # None when no tier covers the next chargeable day


def _days(start: date, end_inclusive: date) -> Iterable[date]:
    d = start
    while d <= end_inclusive:
        yield d
        d += timedelta(days=1)


class TierNotFound(RateNotFound, ValueError):
    pass


def last_free_day(rule: FreeTimeRule, discharge: date) -> date:
    """The last free day; with no free days, the day before the first counted day."""
    first = discharge if rule.starts is FreeTimeStart.DISCHARGE_DAY else discharge + timedelta(1)
    if rule.free_days == 0:
        return first - timedelta(days=1)
    d = first
    counted = 0
    while True:
        if rule._counts(d):
            counted += 1
            if counted == rule.free_days:
                return d
        d += timedelta(days=1)


def rate_for_day(rule: FreeTimeRule, n: int) -> Decimal:
    for t in rule.tiers:
        if n >= t.from_day and (t.to_day is None or n <= t.to_day):
            return t.rate_per_day
    raise TierNotFound(f"No tier covers chargeable day {n}")


def demurrage(
    rule: FreeTimeRule, discharge: date, as_of: date, picked_up: Optional[date] = None
) -> DemurrageResult:
    """Charges accrue for each counted day after the last free day, up to and
    including `as_of` (or the pickup date if earlier)."""
    lfd = last_free_day(rule, discharge)
    end = min(as_of, picked_up) if picked_up else as_of
    breakdown: list[tuple[date, Decimal]] = []
    n = 0
    if end > lfd:
        for d in _days(lfd + timedelta(days=1), end):
            if rule._counts(d):
                n += 1
                breakdown.append((d, rate_for_day(rule, n)))
    total = money(sum((r for _, r in breakdown), Decimal("0")))
    try:
        next_rate: Optional[Decimal] = rate_for_day(rule, n + 1)
    except TierNotFound:  # the total is still defined
        next_rate = None
    return DemurrageResult(lfd, n, breakdown, total, next_rate)
