"""Persist an investigated case: one path for the API and the case workflow (M15.1).
The caller commits, so it can handle a lost race (IntegrityError) in its own way."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session

from .orm import CaseRow
from .repositories import (
    AuditRepository,
    CaseRepository,
    DocumentRepository,
    FindingRepository,
    ProposalRepository,
)
from .workflow import Case


def save_case(
    session: Session,
    case_ref: str,
    scenario_name: str,
    scenario: dict,
    case: Case,
    as_of: date,
    actor: str = "api",
    extra: Optional[dict[str, Any]] = None,
) -> CaseRow:
    row = CaseRepository(session).add(case_ref, case.state.value, case.container_no)
    documents = DocumentRepository(session)
    for d in scenario["documents"]:
        documents.add(row.id, d)
    findings = FindingRepository(session)
    for f in case.findings:
        findings.add(row.id, f)
    if case.proposal is not None:
        ProposalRepository(session).add(row.id, case.proposal)
    audit = AuditRepository(session)
    audit.append(
        row.id,
        actor,
        "case_created",
        {
            "case_ref": case_ref,
            "scenario": scenario_name,
            "as_of": as_of.isoformat(),
            **(extra or {}),
        },
    )
    for e in case.audit.entries:
        audit.append(row.id, e["actor"], e["event"], e["data"])
    return row
