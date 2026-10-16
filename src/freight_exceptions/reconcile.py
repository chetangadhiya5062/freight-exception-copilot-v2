"""Cross-document reconciliation rules. Deterministic: given the same extracted
fields they always produce the same findings, each with evidence references."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Callable, Optional

from . import containers
from .models import Document, Finding

LOW_CONFIDENCE = 0.85
WEIGHT_TOLERANCE_PCT = Decimal("2.0")  # percent
WEIGHT_TOLERANCE_KG = Decimal("50")  # absolute floor


def _by_type(docs: list[Document]) -> dict[str, Document]:
    return {d.doc_type: d for d in docs}


def _norm_text(s: str) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", str(s).upper())
    s = re.sub(r"\b(INC|LLC|LTD|CO|CORP|CORPORATION|COMPANY)\b", " ", s)
    return " ".join(s.split())


def _hts_digits(code: str) -> str:
    return re.sub(r"\D", "", str(code))


def looks_transposed(a: Decimal, b: Decimal) -> bool:
    """True when two numbers use the same digits in a different order (e.g. 1840 vs 1480)."""
    da, db = _hts_digits(str(a)), _hts_digits(str(b))
    return da != db and sorted(da) == sorted(db)


def _compare(
    docs: dict[str, Document],
    field: str,
    types: list[str],
    rule_id: str,
    severity: str,
    label: str,
    normaliser: Callable = lambda v: v,
) -> Optional[Finding]:
    present = [(t, docs[t].get(field)) for t in types if t in docs and docs[t].get(field)]
    if len(present) < 2:
        return None
    values = {t: f.value for t, f in present}
    if len({normaliser(v) for v in values.values()}) <= 1:
        return None
    return Finding(
        rule_id=rule_id,
        severity=severity,
        message=f"{label} differs across documents",
        values=values,
        evidence=[f.evidence.ref() for _, f in present],
    )


def reconcile(doc_list: list[Document]) -> list[Finding]:
    docs = _by_type(doc_list)
    findings: list[Finding] = []

    # 1. Container number: valid check digit and identical everywhere
    for d in doc_list:
        f = d.get("container_no")
        if f and not containers.is_valid(f.value):
            findings.append(
                Finding(
                    "CONTAINER_CHECK_DIGIT",
                    "critical",
                    f"Container number {f.value} fails the ISO 6346 check digit",
                    {d.doc_type: f.value},
                    [f.evidence.ref()],
                )
            )
    f = _compare(
        docs,
        "container_no",
        ["commercial_invoice", "packing_list", "house_bl", "entry_summary_draft"],
        "CONTAINER_MISMATCH",
        "critical",
        "Container number",
        containers.normalise,
    )
    if f:
        findings.append(f)

    # 2. Quantity
    f = _compare(
        docs,
        "quantity",
        ["commercial_invoice", "packing_list", "house_bl"],
        "QUANTITY_MISMATCH",
        "critical",
        "Quantity",
        lambda v: int(v),
    )
    if f:
        findings.append(f)

    # 3. Gross weight with tolerance and transposition hint
    weights = [
        (t, docs[t].get("gross_weight_kg"))
        for t in ["packing_list", "commercial_invoice", "house_bl"]
        if t in docs and docs[t].get("gross_weight_kg")
    ]
    if len(weights) >= 2:
        ref_t, ref_f = weights[0]
        ref_w = Decimal(str(ref_f.value))
        for t, wf in weights[1:]:
            w = Decimal(str(wf.value))
            diff = abs(w - ref_w)
            pct = (diff / ref_w * 100).quantize(Decimal("0.1")) if ref_w else Decimal("0")
            if diff > WEIGHT_TOLERANCE_KG and pct > WEIGHT_TOLERANCE_PCT:
                hint = None
                if looks_transposed(ref_w, w):
                    hint = (
                        f"{t} weight {w} kg uses the same digits as {ref_t} weight {ref_w} kg: "
                        f"likely a keying (transposition) error in {t}"
                    )
                findings.append(
                    Finding(
                        "WEIGHT_VARIANCE",
                        "warning",
                        f"Gross weight differs by {diff} kg ({pct}%)",
                        {ref_t: str(ref_w), t: str(w)},
                        [ref_f.evidence.ref(), wf.evidence.ref()],
                        hypothesis=hint,
                    )
                )

    # 4. HTS classification: invoice vs entry draft
    f = _compare(
        docs,
        "hts_code",
        ["commercial_invoice", "entry_summary_draft"],
        "HTS_MISMATCH",
        "critical",
        "HTS classification",
        _hts_digits,
    )
    if f:
        findings.append(f)

    # 5. Value, origin, consignee
    for field, label, norm, sev, rid in [
        (
            "total_value_usd",
            "Declared value",
            lambda v: Decimal(str(v)),
            "critical",
            "VALUE_MISMATCH",
        ),
        (
            "country_of_origin",
            "Country of origin",
            lambda v: str(v).upper(),
            "critical",
            "ORIGIN_MISMATCH",
        ),
        ("consignee", "Consignee", _norm_text, "warning", "CONSIGNEE_MISMATCH"),
    ]:
        f = _compare(
            docs,
            field,
            ["commercial_invoice", "house_bl", "entry_summary_draft"],
            rid,
            sev,
            label,
            norm,
        )
        if f:
            findings.append(f)

    # 6. Low-confidence extractions are never silently trusted
    for d in doc_list:
        for fld in d.fields.values():
            if fld.evidence.confidence < LOW_CONFIDENCE:
                findings.append(
                    Finding(
                        "LOW_CONFIDENCE",
                        "info",
                        f"{d.doc_type}.{fld.name} extracted with confidence "
                        f"{fld.evidence.confidence:.2f}; needs human check",
                        {fld.name: fld.value},
                        [fld.evidence.ref()],
                    )
                )
    return findings
