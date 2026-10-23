"""Cross-document reconciliation rules. Deterministic: given the same extracted
fields they always produce the same findings, each with evidence references."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Callable, Optional

from . import containers
from .models import Document, Finding
from .settlement import parse_money

LOW_CONFIDENCE = 0.85
WEIGHT_TOLERANCE_PCT = Decimal("2.0")  # percent
WEIGHT_TOLERANCE_KG = Decimal("50")  # absolute floor; also the limit when the reference is 0

_COUNT = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?P<frac>\.\d+)?")
_UNREADABLE = (ValueError, TypeError, ArithmeticError)


def _number(v) -> Decimal:
    """A printed count or weight: plain or grouped in threes ("1,840"), optional decimals."""
    m = _COUNT.fullmatch(str(v).strip())
    if m is None:
        raise ValueError(f"not a number: {v!r}")
    return Decimal(str(v).strip().replace(",", ""))


def _whole(v) -> int:
    n = _number(v)
    if n != n.to_integral_value():
        raise ValueError(f"not a whole number: {v!r}")
    return int(n)


def _money_value(v) -> Decimal:
    return parse_money(str(v))


def _unreadable(label: str, bad: list) -> Finding:
    return Finding(
        "UNREADABLE_NUMBER",
        "warning",
        f"{label} could not be read as a number in {', '.join(t for t, _ in bad)}; "
        "not compared, needs human check",
        {t: str(f.value) for t, f in bad},
        [f.cite() for _, f in bad],
    )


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
) -> list[Finding]:
    present = [(t, docs[t].get(field)) for t in types if t in docs and docs[t].get(field)]
    if len(present) < 2:
        return []
    normalised, bad = {}, []
    for t, f in present:
        try:
            normalised[t] = normaliser(f.value)
        except _UNREADABLE:
            bad.append((t, f))
    if bad:  # never compare a value that could not be read
        return [_unreadable(label, bad)]
    if len(set(normalised.values())) <= 1:
        return []
    return [
        Finding(
            rule_id=rule_id,
            severity=severity,
            message=f"{label} differs across documents",
            values={t: f.value for t, f in present},
            evidence=[f.cite() for _, f in present],
        )
    ]


def _weight_over(ref_w: Decimal, w: Decimal) -> tuple[bool, Optional[Decimal], str]:
    """(over tolerance, percent difference or None, how it was judged)."""
    diff = abs(w - ref_w)
    if ref_w == 0:  # a percentage of 0 is undefined: only the kg tolerance applies
        return diff > WEIGHT_TOLERANCE_KG, None, "reference weight is 0, percent n/a"
    pct = (diff / ref_w * 100).quantize(Decimal("0.1"))
    return diff > WEIGHT_TOLERANCE_KG and pct > WEIGHT_TOLERANCE_PCT, pct, f"{pct}%"


def weight_odd_one_out(doc_list: list[Document]) -> Optional[str]:
    """The document type whose gross weight is the only one off, or None.

    Needs all three weights readable. The odd one differs from both others while those two
    agree; with two documents, or three that all differ, no single document can be blamed."""
    docs = _by_type(doc_list)
    found: dict[str, Decimal] = {}
    for t in ("packing_list", "commercial_invoice", "house_bl"):
        wf = docs[t].get("gross_weight_kg") if t in docs else None
        if not wf:
            return None
        try:
            found[t] = _number(wf.value)
        except _UNREADABLE:
            return None
    for odd, w in found.items():
        a, b = (v for t, v in found.items() if t != odd)
        if not _weight_over(a, b)[0] and _weight_over(a, w)[0] and _weight_over(b, w)[0]:
            return odd
    return None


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
                    [f.cite()],
                )
            )
    findings += _compare(
        docs,
        "container_no",
        ["commercial_invoice", "packing_list", "house_bl", "entry_summary_draft"],
        "CONTAINER_MISMATCH",
        "critical",
        "Container number",
        containers.normalise,
    )

    # 2. Quantity
    findings += _compare(
        docs,
        "quantity",
        ["commercial_invoice", "packing_list", "house_bl"],
        "QUANTITY_MISMATCH",
        "critical",
        "Quantity",
        _whole,
    )

    # 3. Gross weight with tolerance and transposition hint
    weights, bad_weights = [], []
    for t in ["packing_list", "commercial_invoice", "house_bl"]:
        wf = docs[t].get("gross_weight_kg") if t in docs else None
        if not wf:
            continue
        try:
            weights.append((t, wf, _number(wf.value)))
        except _UNREADABLE:
            bad_weights.append((t, wf))
    if bad_weights and len(weights) + len(bad_weights) >= 2:
        findings.append(_unreadable("Gross weight", bad_weights))
    if len(weights) >= 2:
        ref_t, ref_f, ref_w = weights[0]
        for t, wf, w in weights[1:]:
            diff = abs(w - ref_w)
            over, pct, how = _weight_over(ref_w, w)
            if over:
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
                        f"Gross weight differs by {diff} kg ({how})",
                        {ref_t: str(ref_w), t: str(w)},
                        [ref_f.cite(), wf.cite()],
                        hypothesis=hint,
                    )
                )

    # 4. HTS classification: invoice vs entry draft
    findings += _compare(
        docs,
        "hts_code",
        ["commercial_invoice", "entry_summary_draft"],
        "HTS_MISMATCH",
        "critical",
        "HTS classification",
        _hts_digits,
    )

    # 5. Value, origin, consignee
    for field, label, norm, sev, rid in [
        (
            "total_value_usd",
            "Declared value",
            _money_value,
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
        findings += _compare(
            docs,
            field,
            ["commercial_invoice", "house_bl", "entry_summary_draft"],
            rid,
            sev,
            label,
            norm,
        )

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
                        [fld.cite()],
                    )
                )
            if fld.evidence.bbox is None:
                findings.append(
                    Finding(
                        "NO_EVIDENCE_BOX",
                        "info",
                        f"{d.doc_type}.{fld.name} has no trusted box on the page; "
                        "needs human check",
                        {fld.name: fld.value},
                        [fld.cite()],
                    )
                )
    return findings
