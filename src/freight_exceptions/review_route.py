"""Review routing (R7, D36, ADR-039): which extracted fields a human must look at.

A VLM field is routed when
  - Tesseract read no value for it ("ocr_missing": nothing confirms the VLM value),
  - Tesseract read another value after the E1 normaliser ("ocr_disagrees"), or
  - a cross-document check that compares the field fails on the VLM values (the rule name).
The VLM's own confidence is not used (it is uncalibrated, P50). Deterministic: no model, no
threshold. Not wired into the case pipeline; the API exposes it read-only as GET /cases/{ref}/review (M16.1)."""

from __future__ import annotations

from typing import Any, Optional

from .e1 import normalise
from .extract import FIELDS
from .models import Document
from .reconcile import reconcile

OCR_MISSING = "ocr_missing"
OCR_DISAGREES = "ocr_disagrees"
VLM_MISSING = "vlm_missing"

# The cross-document rules of reconcile.reconcile and the field each one compares.
RULE_FIELD = {
    "CONTAINER_MISMATCH": "container_no",
    "QUANTITY_MISMATCH": "quantity",
    "WEIGHT_VARIANCE": "gross_weight_kg",
    "HTS_MISMATCH": "hts_code",
    "VALUE_MISMATCH": "total_value_usd",
    "ORIGIN_MISMATCH": "country_of_origin",
    "CONSIGNEE_MISMATCH": "consignee",
}
# UNREADABLE_NUMBER is raised inside a compare; its message starts with the compare's label.
LABEL_FIELD = {
    "Container number": "container_no",
    "Quantity": "quantity",
    "Gross weight": "gross_weight_kg",
    "HTS classification": "hts_code",
    "Declared value": "total_value_usd",
    "Country of origin": "country_of_origin",
    "Consignee": "consignee",
}
UNREADABLE = "UNREADABLE_NUMBER"

Key = tuple[str, str]  # (doc_type, field)


def ocr_reason(field: str, vlm: Optional[str], ocr: Optional[str]) -> Optional[str]:
    """The reason the OCR reading routes a field, or None when it confirms the VLM value."""
    if vlm is None:
        return VLM_MISSING
    if ocr is None or not ocr.strip():
        return OCR_MISSING
    return None if normalise(field, vlm) == normalise(field, ocr) else OCR_DISAGREES


def _field_of(finding) -> Optional[str]:
    if finding.rule_id in RULE_FIELD:
        return RULE_FIELD[finding.rule_id]
    if finding.rule_id == UNREADABLE:
        for label, name in LABEL_FIELD.items():
            if finding.message.startswith(label):
                return name
    return None


def reconcile_reasons(pages: list[dict[str, Any]]) -> dict[Key, list[str]]:
    """Failed cross-document checks on the VLM values: (doc_type, field) -> rule names."""
    docs = []
    for p in pages:
        if not p.get("valid"):
            continue
        fields = {k: v for k, v in p["fields"].items() if v.get("value") is not None}
        docs.append(Document.from_json({**p, "fields": fields}))
    out: dict[Key, list[str]] = {}
    for f in reconcile(docs):
        name = _field_of(f)
        if name is None:
            continue
        for doc_type in f.values:
            out.setdefault((doc_type, name), []).append(f.rule_id)
    return out


def _value(page: Optional[dict[str, Any]], name: str) -> Optional[str]:
    if page is None or not page.get("valid"):
        return None
    return (page["fields"].get(name) or {}).get("value")


def route(vlm_pages: list[dict[str, Any]], ocr_pages: list[dict[str, Any]]) -> dict[Key, list[str]]:
    """Routed fields of one bundle: (doc_type, field) -> sorted reasons. Fields that no rule
    routes are absent."""
    ocr = {p["doc_type"]: p for p in ocr_pages}
    reasons = reconcile_reasons(vlm_pages)
    for p in vlm_pages:
        doc_type = p["doc_type"]
        vlm = p if p.get("valid") else None
        for name in FIELDS[doc_type]:
            r = ocr_reason(name, _value(vlm, name), _value(ocr.get(doc_type), name))
            if r is not None:
                reasons.setdefault((doc_type, name), []).append(r)
    return {key: sorted(set(r)) for key, r in reasons.items()}
