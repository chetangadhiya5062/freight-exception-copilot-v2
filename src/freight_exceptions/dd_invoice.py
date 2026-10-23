"""Demurrage & detention invoice checks based on the US FMC billing rule
(46 CFR Part 541, effective 28 May 2024).

Simplified for the prototype - verify against the current regulation text and
counsel before relying on it. Checks:
  * issued within 30 calendar days of the last incurred charge
  * required content present (identifying, timing, rate, dispute information,
    compliance statement)
  * billed amount matches our own deterministic recomputation
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Callable

from .settlement import FreeTimeRule, demurrage, parse_money

REQUIRED_FIELDS = {
    "bl_number": "Bill of Lading number",
    "container_no": "Container number",
    "billed_party_basis": "Basis for why the billed party is liable",
    "invoice_date": "Invoice date",
    "due_date": "Invoice due date",
    "charge_start": "First date of charges",
    "charge_end": "Last date of charges",
    "free_time_days": "Free time allowed",
    "rates": "Applicable rate(s) and how the amount was calculated",
    "total_amount_usd": "Total amount due",
    "dispute_contact": "Contact / URL for disputes and mitigation requests",
    "dispute_deadline": "Deadline to request mitigation, refund or waiver",
    "fmc_compliance_statement": "Statement that the charges are consistent with FMC rules",
}


@dataclass
class InvoiceCheck:
    invoice_id: str
    defects: list[str] = field(default_factory=list)
    recomputed_total: Decimal | None = None
    billed_total: Decimal | None = None
    enforceable: bool = True
    dispute_by: date | None = None

    @property
    def disputable(self) -> bool:
        return bool(self.defects)


def _read(inv: dict, key: str, parse: Callable[[Any], Any], res: InvoiceCheck) -> Any:
    """The parsed field, or None when it is absent (already a defect) or unreadable (a defect
    is added here). A malformed invoice must end as a defect, never as an exception."""
    raw = inv.get(key)
    if raw in (None, "", []):
        return None
    try:
        return parse(raw)
    except (ValueError, TypeError, ArithmeticError):
        res.defects.append(
            f"Missing required content: {REQUIRED_FIELDS[key]} (unreadable: {raw!r})"
        )
        return None


def _whole_days(raw: Any) -> int:
    if isinstance(raw, bool) or (isinstance(raw, (int, Decimal)) and raw != int(raw)):
        raise ValueError(raw)
    return int(raw) if isinstance(raw, (int, Decimal)) else int(str(raw).strip())


def check_invoice(
    inv: dict, rule: FreeTimeRule, discharge: date, picked_up: date | None = None
) -> InvoiceCheck:
    res = InvoiceCheck(invoice_id=inv.get("invoice_id", "?"))

    for key, label in REQUIRED_FIELDS.items():
        if inv.get(key) in (None, "", []):
            res.defects.append(f"Missing required content: {label}")

    issued = _read(inv, "invoice_date", date.fromisoformat, res)
    last_charge = _read(inv, "charge_end", date.fromisoformat, res)
    first_charge = _read(inv, "charge_start", date.fromisoformat, res)
    free_days = _read(inv, "free_time_days", _whole_days, res)
    billed = _read(inv, "total_amount_usd", parse_money, res)

    if issued and last_charge:
        gap = (issued - last_charge).days
        if gap > 30:
            res.defects.append(f"Issued {gap} days after last charge (limit 30)")
            res.enforceable = False
        elif gap < 0:
            res.defects.append(f"Invoice dated {-gap} days before the last charge ({last_charge})")
        res.dispute_by = issued + timedelta(days=30)

    if free_days is not None and free_days != rule.free_days:
        res.defects.append(
            f"Invoice applies {inv['free_time_days']} free days; contract gives {rule.free_days}"
        )

    if billed is not None and last_charge:
        ours = demurrage(rule, discharge, last_charge, picked_up)
        res.recomputed_total = ours.total
        res.billed_total = billed
        if billed != ours.total:
            res.defects.append(
                f"Billed USD {billed} but contract gives USD {ours.total} "
                f"(last free day {ours.last_free_day}, {ours.chargeable_days} chargeable days)"
            )
        if first_charge and first_charge <= ours.last_free_day:
            res.defects.append(
                f"Charges start on {inv['charge_start']}, still within free time (last free day {ours.last_free_day})"
            )

    if any(d.startswith("Missing required content") for d in res.defects):
        res.enforceable = False
    return res
