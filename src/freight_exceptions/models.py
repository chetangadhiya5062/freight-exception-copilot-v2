"""Core data model. Every extracted value carries provenance (document, page,
bounding box, confidence) so any finding can be traced back to its evidence."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any, Optional

_BOX_REF = re.compile(r"[^#]+#p([1-9][0-9]*)\[(\d+), (\d+), (\d+), (\d+)\]")
_TOOL_REF = re.compile(r"tool:extract:[^#]+#p[1-9][0-9]*/[A-Za-z0-9_]+")


def valid_ref(ref: object) -> bool:
    """An evidence reference: `<doc>#p<page>[x0, y0, x1, y1]` with a real box, or a tool-result
    reference `tool:extract:<doc>#p<page>/<field>` when the page has no trusted box."""
    if not isinstance(ref, str):
        return False
    if _TOOL_REF.fullmatch(ref):
        return True
    m = _BOX_REF.fullmatch(ref)
    if m is None:
        return False
    x0, y0, x1, y1 = (int(v) for v in m.groups()[1:])
    return x0 < x1 and y0 < y1


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


@dataclass(frozen=True)
class Evidence:
    doc_id: str
    page: int
    bbox: Optional[tuple]  # (x0, y0, x1, y1) in page points; None = no trusted box
    confidence: float
    extractor: str = "synthetic-v1"

    def __post_init__(self) -> None:
        if not _is_int(self.page) or self.page < 1:
            raise ValueError(f"page must be an integer >= 1, got {self.page!r}")
        c = self.confidence
        if isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 <= c <= 1:
            raise ValueError(f"confidence must be a number in [0, 1], got {c!r}")
        if self.bbox is not None:
            b = self.bbox
            if (
                len(b) != 4
                or not all(_is_int(v) and v >= 0 for v in b)
                or not (b[0] < b[2] and b[1] < b[3])
            ):
                raise ValueError(
                    f"bbox must be 4 integers (x0, y0, x1, y1) with x0<x1, y0<y1: {b!r}"
                )

    def ref(self) -> Optional[str]:
        """The box reference, or None when there is no trusted box."""
        if self.bbox is None:
            return None
        return f"{self.doc_id}#p{self.page}{list(self.bbox)}"


@dataclass(frozen=True)
class ExtractedField:
    name: str
    value: Any
    evidence: Evidence

    def cite(self) -> str:
        """What a finding cites: the box reference, else the extraction result it was read from."""
        return self.evidence.ref() or (
            f"tool:extract:{self.evidence.doc_id}#p{self.evidence.page}/{self.name}"
        )


@dataclass
class Document:
    doc_id: str
    doc_type: str  # commercial_invoice | packing_list | house_bl | entry_summary_draft
    fields: dict[str, ExtractedField] = field(default_factory=dict)
    source_sha256: Optional[str] = None  # sha256 of the file the fields were read from

    def get(self, name: str) -> Optional[ExtractedField]:
        return self.fields.get(name)

    @staticmethod
    def from_json(obj: dict) -> "Document":
        """Page and confidence are required. A box is used only when the page's boxes are
        trusted (`bbox_trusted` is not false) and the field has one; otherwise there is none."""
        doc = Document(doc_id=obj["doc_id"], doc_type=obj["doc_type"])
        trusted = obj.get("bbox_trusted", True) is not False
        for name, f in obj["fields"].items():
            where = f"{doc.doc_id}.{name}"
            for key in ("value", "page", "confidence"):
                if key not in f:
                    raise ValueError(f"{where}: missing {key}")
            raw_box = f.get("bbox") if trusted else None
            try:
                ev = Evidence(
                    doc_id=doc.doc_id,
                    page=f["page"],
                    bbox=None if raw_box is None else tuple(raw_box),
                    confidence=_confidence(f["confidence"]),
                    extractor=obj.get("extractor", "synthetic-v1"),
                )
            except (ValueError, TypeError) as e:
                raise ValueError(f"{where}: {e}") from None
            doc.fields[name] = ExtractedField(name=name, value=f["value"], evidence=ev)
        return doc


def _confidence(v: Any) -> float:
    if isinstance(v, bool):
        raise ValueError(f"confidence must be a number in [0, 1], got {v!r}")
    try:
        return float(v)
    except (ValueError, TypeError):
        raise ValueError(f"confidence must be a number in [0, 1], got {v!r}") from None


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
