"""Pydantic request and response schemas for the HTTP API. Money and quantities in finding
values are strings (Decimal text), never JSON numbers."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCENARIO_PATTERN = r"^scenario_[a-z0-9_]+$"


class CaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_ref: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    scenario: str = Field(
        pattern=SCENARIO_PATTERN,
        description="Name of a synthetic scenario folder under data/",
        examples=["scenario_zxou8849202"],
    )
    as_of: Optional[date] = Field(
        default=None, description="Evaluation date; defaults to the scenario's as_of"
    )


class CaseOut(BaseModel):
    case_ref: str
    container_no: Optional[str]
    state: str
    finding_count: int
    created_at: datetime
    top_severity: Optional[str] = Field(
        default=None, description="Highest stored finding severity; null when there are no findings"
    )
    demurrage_accrued: Optional[str] = Field(
        default=None,
        description="USD, as stored with the latest proposal; null when not stored",
    )


# Design choice (ADR-041): the smallest US-letter frame (points) that holds every stored box of the
# scenario; the scenario files never state their units. The UI draws a page of this size.
PAGE_FRAME = {"width": 612, "height": 792, "origin": "top-left", "units": "stored bbox units"}


class PageFrame(BaseModel):
    width: int
    height: int
    origin: Literal["top-left"]
    units: str = Field(description="The stored boxes' own units; the scenario does not state them")


class ReviewField(BaseModel):
    doc_ref: str
    doc_type: str
    field: str
    value: Any = Field(description="The stored value, as stored (money is a string)")
    page: Optional[int] = Field(description="Page of the stored box; null for a field not stored")
    bbox: Optional[list[int]] = Field(
        description="[x0, y0, x1, y1] integers in page_frame coordinates, origin top-left"
    )
    reasons: list[str] = Field(description="ADR-039 reasons; empty when no rule routes the field")


class ReviewOut(BaseModel):
    case_ref: str
    page_frame: PageFrame
    second_reading: Literal["not_stored"] = Field(
        description="Live cases keep one reading per field, so ocr_missing is expected (ADR-040)"
    )
    fields: list[ReviewField]


class ActionStatus(BaseModel):
    index: int
    decision: Optional[Literal["approve", "reject"]]
    approver: Optional[str]
    execution_status: Optional[str]


class CaseStatusOut(BaseModel):
    case_ref: str
    state: str
    finished: bool = Field(description="True when the state has no exit; the stream then ends")
    actions: list[ActionStatus]


class EvidenceBox(BaseModel):
    ref: str = Field(description="The evidence string this box was matched to, equal to it")
    doc_ref: str
    page: int
    bbox: list[int]


class FindingOut(BaseModel):
    rule_id: str
    severity: str
    message: str
    values: dict[str, Any]
    evidence: list[str] = Field(min_length=1)
    hypothesis: Optional[str] = Field(
        default=None, description="An assumption to confirm, kept separate from the facts"
    )
    evidence_boxes: list[EvidenceBox] = Field(
        default_factory=list,
        description="Boxes for the evidence references that equal a stored field's box reference",
    )


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[Any] = Field(default_factory=list)


class ErrorOut(BaseModel):
    error: ErrorBody


HASH_PATTERN = r"^[0-9a-f]{64}$"
IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9_.:-]{8,128}$"


class ActionOut(BaseModel):
    index: int
    action_type: str
    target_system: str
    payload: dict[str, Any]
    payload_hash: str = Field(description="SHA-256 of the canonical payload; approve this hash")
    risk: str
    required_role: str
    rationale: str


class ProposalOut(BaseModel):
    case_ref: str
    facts: list[str]
    assumptions: list[str] = Field(description="To confirm; kept separate from the facts")
    open_questions: list[str]
    money: dict[str, str] = Field(description="Decimal amounts in USD, as strings")
    actions: list[ActionOut]
    created_at: datetime


class ApprovalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_index: int = Field(ge=0)
    approver: str = Field(min_length=1, max_length=128)
    role: str = Field(min_length=1, max_length=64, examples=["coordinator"])
    decision: Literal["approve", "reject"] = "approve"
    payload_hash: str = Field(pattern=HASH_PATTERN)
    licence_id: Optional[str] = Field(
        default=None, max_length=64, description="Required for regulated (customs) actions"
    )

    @field_validator("approver", "licence_id")
    @classmethod
    def _not_blank(cls, v: Optional[str]) -> Optional[str]:
        """Checked, not stripped: the stored value is what was sent (ADR-041)."""
        if v is not None and not v.strip():
            raise ValueError("must not be blank")
        return v


class ApprovalOut(BaseModel):
    action_index: int
    approver: str
    role: str
    decision: str
    payload_hash: str
    licence_id: Optional[str]
    created_at: datetime


class ExecutionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_index: int = Field(ge=0)
    payload_hash: str = Field(pattern=HASH_PATTERN, description="The approved payload hash")


class ExecutionOut(BaseModel):
    action_index: int
    action_type: str
    target_system: str
    idempotency_key: str
    payload_hash: str
    status: str
    tool_status: str
    ref: str
    created_at: datetime
