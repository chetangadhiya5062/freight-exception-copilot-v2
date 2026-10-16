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

from .settlement import FreeTimeRule, demurrage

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


def check_invoice(inv: dict, rule: FreeTimeRule, discharge: date) -> InvoiceCheck:
    res = InvoiceCheck(invoice_id=inv.get("invoice_id", "?"))

    for key, label in REQUIRED_FIELDS.items():
        if inv.get(key) in (None, "", []):
            res.defects.append(f"Missing required content: {label}")

    if inv.get("invoice_date") and inv.get("charge_end"):
        issued = date.fromisoformat(inv["invoice_date"])
        last_charge = date.fromisoformat(inv["charge_end"])
        if (issued - last_charge).days > 30:
            res.defects.append(
                f"Issued {(issued - last_charge).days} days after last charge (limit 30)"
            )
            res.enforceable = False
        res.dispute_by = issued + timedelta(days=30)

    if inv.get("free_time_days") is not None and int(inv["free_time_days"]) != rule.free_days:
        res.defects.append(
            f"Invoice applies {inv['free_time_days']} free days; contract gives {rule.free_days}"
        )

    if inv.get("total_amount_usd") is not None and inv.get("charge_end"):
        ours = demurrage(rule, discharge, date.fromisoformat(inv["charge_end"]))
        res.recomputed_total = ours.total
        res.billed_total = Decimal(str(inv["total_amount_usd"]))
        if res.billed_total != ours.total:
            res.defects.append(
                f"Billed USD {res.billed_total} but contract gives USD {ours.total} "
                f"(last free day {ours.last_free_day}, {ours.chargeable_days} chargeable days)"
            )
        if (
            inv.get("charge_start")
            and date.fromisoformat(inv["charge_start"]) <= ours.last_free_day
        ):
            res.defects.append(
                f"Charges start on {inv['charge_start']}, still within free time (last free day {ours.last_free_day})"
            )

    if any(d.startswith("Missing required content") for d in res.defects):
        res.enforceable = False
    return res
