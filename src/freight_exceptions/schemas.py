"""Pydantic request and response schemas for the HTTP API. Money and quantities in finding
values are strings (Decimal text), never JSON numbers."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

SCENARIO_PATTERN = r"^scenario_[a-z0-9_]+$"


class CaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_ref: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    scenario: str = Field(
        pattern=SCENARIO_PATTERN,
        description="Name of a synthetic scenario folder under data/",
        examples=["scenario_mscu8849201"],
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


class FindingOut(BaseModel):
    rule_id: str
    severity: str
    message: str
    values: dict[str, Any]
    evidence: list[str] = Field(min_length=1)
    hypothesis: Optional[str] = Field(
        default=None, description="An assumption to confirm, kept separate from the facts"
    )


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[Any] = Field(default_factory=list)


class ErrorOut(BaseModel):
    error: ErrorBody
