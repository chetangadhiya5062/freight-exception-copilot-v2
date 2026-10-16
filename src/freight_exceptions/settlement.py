"""Deterministic settlement math: duties, CBP user fees, free time and demurrage.

All money is Decimal and rounded half-up to cents. No floats, no model output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Optional

from .rates import RateTable

CENT = Decimal("0.01")


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- duties & fees


@dataclass
class DutyResult:
    hts: str
    entered_value: Decimal
    base_rate: Decimal
    base_duty: Decimal
    additional: list[tuple[str, Decimal, Decimal]]  # (key, rate, amount)
    total_duty: Decimal


def duty(
    table: RateTable, hts10: str, entered_value: Decimal, entry_date: date, origin: str
) -> DutyResult:
    base = table.lookup(f"duty:{hts10}", entry_date, origin=None)
    base_amt = money(entered_value * base.rate)
    addl = [
        (e.key, e.rate, money(entered_value * e.rate))
        for e in table.additional_duties(hts10, entry_date, origin)
    ]
    total = base_amt + sum((a[2] for a in addl), Decimal("0"))
    return DutyResult(hts10, entered_value, base.rate, base_amt, addl, money(total))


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


@dataclass
class FreeTimeRule:
    free_days: int
    tiers: list[Tier]
    starts: str = "day_after_discharge"  # or "discharge_day"
    exclude_weekends: bool = False
    holidays: frozenset = field(default_factory=frozenset)

    @staticmethod
    def from_json(obj: dict) -> "FreeTimeRule":
        return FreeTimeRule(
            free_days=int(obj["free_days"]),
            tiers=[
                Tier(t["from_day"], t.get("to_day"), Decimal(str(t["rate_per_day"])))
                for t in obj["tiers"]
            ],
            starts=obj.get("starts", "day_after_discharge"),
            exclude_weekends=bool(obj.get("exclude_weekends", False)),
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
    next_day_rate: Decimal


def _days(start: date, end_inclusive: date) -> Iterable[date]:
    d = start
    while d <= end_inclusive:
        yield d
        d += timedelta(days=1)


def last_free_day(rule: FreeTimeRule, discharge: date) -> date:
    d = discharge if rule.starts == "discharge_day" else discharge + timedelta(days=1)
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
    raise ValueError(f"No tier covers chargeable day {n}")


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
    return DemurrageResult(lfd, n, breakdown, total, rate_for_day(rule, n + 1))
