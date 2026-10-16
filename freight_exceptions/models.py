"""Core data model. Every extracted value carries provenance (document, page,
bounding box, confidence) so any finding can be traced back to its evidence."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from decimal import Decimal
from typing import Any, Optional


@dataclass(frozen=True)
class Evidence:
    doc_id: str
    page: int
    bbox: tuple  # (x0, y0, x1, y1) in page points
    confidence: float
    extractor: str = "synthetic-v1"

    def ref(self) -> str:
        return f"{self.doc_id}#p{self.page}{list(self.bbox)}"


@dataclass(frozen=True)
class ExtractedField:
    name: str
    value: Any
    evidence: Evidence


@dataclass
class Document:
    doc_id: str
    doc_type: str  # commercial_invoice | packing_list | house_bl | entry_summary_draft
    fields: dict[str, ExtractedField] = field(default_factory=dict)

    def get(self, name: str) -> Optional[ExtractedField]:
        return self.fields.get(name)

    @staticmethod
    def from_json(obj: dict) -> "Document":
        doc = Document(doc_id=obj["doc_id"], doc_type=obj["doc_type"])
        for name, f in obj["fields"].items():
            ev = Evidence(
                doc_id=obj["doc_id"],
                page=f.get("page", 1),
                bbox=tuple(f.get("bbox", (0, 0, 0, 0))),
                confidence=float(f.get("confidence", 1.0)),
                extractor=obj.get("extractor", "synthetic-v1"),
            )
            doc.fields[name] = ExtractedField(name=name, value=f["value"], evidence=ev)
        return doc


@dataclass
class Finding:
    rule_id: str
    severity: str  # info | warning | critical
    message: str
    values: dict[str, Any]
    evidence: list[str]
    hypothesis: Optional[str] = None  # an assumption, kept separate from facts

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ProposedAction:
    action_type: str
    target_system: str
    payload: dict
    risk: str  # read | draft | write | regulated_write
    required_role: str  # coordinator | licensed_broker | finance
    rationale: str


@dataclass
class Proposal:
    case_id: str
    facts: list[str]
    assumptions: list[str]
    findings: list[Finding]
    money_at_risk: dict[str, Decimal]
    actions: list[ProposedAction]
    open_questions: list[str] = field(default_factory=list)
