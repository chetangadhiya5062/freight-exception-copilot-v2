"""HTTP API (FastAPI) over the Postgres repositories.

    uv run uvicorn freight_exceptions.api:app

POST /cases runs the read-only investigation of a synthetic scenario from data/ and stores
the case, its findings, its proposal and the audit entries. Rates come from the `rates` table;
a missing rate escalates the case, never a fallback. Every error has the shape of ErrorOut.

An approval is bound to the hash of the exact stored payload. An execution needs an
`Idempotency-Key` header: the same key with the same body returns the stored result without a
second write; the same key with another body is rejected. Writes go to a mock tool server."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Optional

import sqlalchemy as sa
from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from temporalio.service import RPCError, RPCStatusCode

from .approval_signal import Signaller, default_signaller
from .audit import canonical, sha256
from .case_events import EventTiming, event_stream, snapshot
from .case_execute import DurableTarget
from .case_store import save_case
from .evidence_boxes import evidence_boxes
from .orm import ApprovalRow, CaseRow, ExecutionRow, FindingRow, ProposalRow
from .repositories import (
    ApprovalRepository,
    AuditRepository,
    CaseRepository,
    DocumentRepository,
    ExecutionRepository,
    FindingRepository,
    ProposalRepository,
    RateRepository,
)
from .review_route import route
from .schemas import (
    IDEMPOTENCY_KEY_PATTERN,
    PAGE_FRAME,
    ActionOut,
    ApprovalCreate,
    ApprovalOut,
    CaseCreate,
    CaseOut,
    CaseStatusOut,
    ErrorOut,
    ExecutionCreate,
    ExecutionOut,
    FindingOut,
    ProposalOut,
    ReviewField,
    ReviewOut,
)
from .settings import DbSettings
from .workflow import (
    ALLOWED,
    ApprovalError,
    Case,
    State,
    check_approver,
    idempotency_key,
    investigate,
    load_scenario,
    propose,
    run_write,
    target_matches,
)

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
EXCEPTION_TYPE = "CUSTOMS_HOLD"

_STATUS_CODES = {404: "not_found", 405: "method_not_allowed", 409: "conflict"}
_DECIDING = {State.AWAITING_APPROVAL.value, State.EXECUTING.value}
# as_of may be at most this many years after the entry date: customs records are kept 5 years
# from entry (19 CFR 163.4, docs/design.md "Compliance"), so later dates have no records to cite.
AS_OF_MAX_YEARS_AFTER_ENTRY = 5


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def _error(status: int, code: str, message: str, details: Optional[list] = None) -> JSONResponse:
    body = ErrorOut(error={"code": code, "message": message, "details": details or []})
    return JSONResponse(status_code=status, content=jsonable_encoder(body))


def _years_after(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 February in a year that has none
        return d.replace(year=d.year + years, day=28)


def _errors(*statuses: int) -> dict:
    return {s: {"model": ErrorOut} for s in statuses}


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as s:
        yield s


DbSession = Annotated[Session, Depends(get_session)]


_SEVERITY_ORDER = ("critical", "warning", "info")


def _case_out(session: Session, row: CaseRow) -> CaseOut:
    count = session.scalar(
        sa.select(sa.func.count()).select_from(FindingRow).where(FindingRow.case_id == row.id)
    )
    stored = set(
        session.scalars(sa.select(FindingRow.severity).where(FindingRow.case_id == row.id))
    )
    top = next((s for s in _SEVERITY_ORDER if s in stored), None)
    prop = ProposalRepository(session).latest(row.id)
    accrued = (
        ProposalRepository(session).amounts(prop.id).get("demurrage_accrued") if prop else None
    )
    return CaseOut(
        case_ref=row.case_ref,
        container_no=row.container_no,
        state=row.state,
        finding_count=count,
        created_at=row.created_at,
        top_severity=top,
        demurrage_accrued=None if accrued is None else str(accrued),
    )


def _get_case(session: Session, case_ref: str) -> CaseRow:
    row = CaseRepository(session).get(case_ref)
    if row is None:
        raise ApiError(404, "not_found", f"case {case_ref!r} not found")
    return row


def _proposal_for(session: Session, row: CaseRow) -> ProposalRow:
    prop = ProposalRepository(session).latest(row.id)
    if prop is None:
        raise ApiError(404, "not_found", f"case {row.case_ref!r} has no proposal")
    return prop


def _action(prop: ProposalRow, index: int) -> dict[str, Any]:
    if index >= len(prop.actions):
        raise ApiError(422, "unknown_action", f"proposal has no action {index}")
    return prop.actions[index]


def _payload_hash(action: dict[str, Any]) -> str:
    """Recomputed from the stored payload, so an edit after approval is caught."""
    return sha256(canonical(action["payload"]))


def _move(session: Session, row: CaseRow, to: State, why: str) -> None:
    frm = State(row.state)
    if to not in ALLOWED[frm]:
        raise ApiError(409, "invalid_state", f"{frm.value} -> {to.value} not allowed")
    AuditRepository(session).append(
        row.id, "api", "state_change", {"from": frm.value, "to": to.value, "why": why}
    )
    row.state = to.value


def _finish(session: Session, row: CaseRow, prop: ProposalRow, tools: Any) -> None:
    """Once every action has a decision: all rejected -> INVESTIGATING; every approved action
    applied -> VERIFYING, re-read in the target, then RESOLVED (or back to INVESTIGATING)."""
    approvals = ApprovalRepository(session).list_for_proposal(prop.id)
    if len(approvals) < len(prop.actions):
        return
    approved = [a for a in approvals if a.decision == "approve"]
    if not approved:
        _move(session, row, State.INVESTIGATING, "all actions rejected")
        return
    execs = [ExecutionRepository(session).for_approval(a.id) for a in approved]
    if any(e is None or e.status != "applied" for e in execs):
        return
    _move(session, row, State.VERIFYING, "re-reading external state")
    if all(target_matches(tools, e.result["tool_key"], e.payload_hash) for e in execs):
        _move(session, row, State.RESOLVED, "all actions confirmed in target systems")
    else:
        _move(session, row, State.INVESTIGATING, "verification mismatch")


def _signal_workflow(signaller: Optional[Signaller], session: Session, row: CaseRow) -> None:
    """After the commit. The approval stays whatever happens here: a failed signal is logged and
    audited, and the workflow's timer finds the decision anyway (ADR-037)."""
    if signaller is None:
        return
    try:
        signaller(row.case_ref)
    except Exception as e:  # noqa: BLE001 - the approval is already committed
        # A case made by POST /cases has no workflow: the server says NOT_FOUND (ADR-041).
        # Only the type name and a fixed reason are stored, never the server's text (rule 7).
        no_workflow = isinstance(e, RPCError) and e.status == RPCStatusCode.NOT_FOUND
        reason = "workflow_not_found" if no_workflow else "signal_failed"
        logger.warning("approval signal for %s failed: %s", row.case_ref, type(e).__name__)
        AuditRepository(session).append(
            row.id, "api", "approval_signal_failed", {"error": type(e).__name__, "reason": reason}
        )
        session.commit()


def _approval_out(a: ApprovalRow) -> ApprovalOut:
    return ApprovalOut(
        action_index=a.action_index,
        approver=a.approver,
        role=a.role,
        decision=a.decision,
        payload_hash=a.payload_hash,
        licence_id=a.licence_id,
        created_at=a.created_at,
    )


def _execution_out(e: ExecutionRow, a: ApprovalRow) -> ExecutionOut:
    return ExecutionOut(
        action_index=a.action_index,
        action_type=e.action_type,
        target_system=e.target_system,
        idempotency_key=e.idempotency_key,
        payload_hash=e.payload_hash,
        status=e.status,
        tool_status=e.result["tool_status"],
        ref=e.result["ref"],
        created_at=e.created_at,
    )


def create_app(
    data_dir: Path = ROOT / "data",
    tools: Optional[Any] = None,
    signaller: Optional[Signaller] = None,
    events: Optional[EventTiming] = None,
) -> FastAPI:
    timing = events or EventTiming()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = sa.create_engine(DbSettings.from_env().sqlalchemy_url)
        yield
        app.state.engine.dispose()

    app = FastAPI(
        title="Freight Exception Copilot API",
        version="0.1.0",
        lifespan=lifespan,
        responses=_errors(422, 500),
    )
    # B8 (ADR-038): the default target keeps its writes in Postgres, not in process memory.
    app.state.tools = tools or DurableTarget(lambda: app.state.engine)
    app.state.signaller = signaller

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error(exc.status_code, _STATUS_CODES.get(exc.status_code, "http_error"), exc.detail)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        return _error(422, "validation_error", "request is not valid", details)

    @app.exception_handler(Exception)
    async def _unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        return _error(500, "internal_error", "internal server error")

    @app.post("/cases", status_code=201, response_model=CaseOut, responses=_errors(409, 422))
    def create_case(body: CaseCreate, response: Response, session: DbSession) -> CaseOut:
        folder = data_dir / body.scenario
        if not (folder / "shipment.json").is_file():
            raise ApiError(422, "unknown_scenario", f"scenario {body.scenario!r} not found")
        cases = CaseRepository(session)
        if cases.get(body.case_ref) is not None:
            raise ApiError(409, "conflict", f"case {body.case_ref!r} already exists")

        sc = load_scenario(folder)
        as_of = body.as_of or date.fromisoformat(sc["shipment"]["as_of"])
        latest = _years_after(
            date.fromisoformat(sc["shipment"]["entry_date"]), AS_OF_MAX_YEARS_AFTER_ENTRY
        )
        if as_of > latest:
            raise ApiError(
                422,
                "as_of_out_of_range",
                f"as_of is more than {AS_OF_MAX_YEARS_AFTER_ENTRY} years after entry (latest {latest})",
            )
        case = Case(body.case_ref, sc["shipment"]["container_no"], EXCEPTION_TYPE)
        investigate(
            case, sc, RateRepository(session).table(), data_dir / "tariff_tree_subset.json", as_of
        )
        if case.state == State.INVESTIGATING:
            propose(case, sc)

        try:
            row = save_case(session, body.case_ref, body.scenario, sc, case, as_of)
            session.commit()
        except IntegrityError:
            session.rollback()
            raise ApiError(409, "conflict", f"case {body.case_ref!r} already exists") from None
        session.refresh(row)
        response.headers["Location"] = f"/cases/{row.case_ref}"
        return _case_out(session, row)

    @app.get("/cases", response_model=list[CaseOut])
    def list_cases(
        session: DbSession, limit: Annotated[int, Query(ge=1, le=200)] = 100
    ) -> list[CaseOut]:
        return [_case_out(session, r) for r in CaseRepository(session).list(limit)]

    @app.get("/cases/{case_ref}/review", response_model=ReviewOut, responses=_errors(404))
    def get_review(case_ref: str, session: DbSession) -> ReviewOut:
        row = _get_case(session, case_ref)
        pages = DocumentRepository(session).pages_for_case(row.id)
        # One stored reading per field: no OCR pages, so route() gives ocr_missing (ADR-040).
        routed = route(pages, [])
        fields, seen = [], set()
        for p in pages:
            for name, f in p["fields"].items():
                key = (p["doc_type"], name)
                seen.add(key)
                fields.append(
                    ReviewField(
                        doc_ref=p["doc_id"],
                        doc_type=p["doc_type"],
                        field=name,
                        value=f["value"],
                        page=f["page"],
                        bbox=f["bbox"],
                        reasons=routed.get(key, []),
                    )
                )
        for p in pages:  # a field the document type expects but the case did not store
            for key, reasons in routed.items():
                if key[0] == p["doc_type"] and key not in seen:
                    seen.add(key)
                    fields.append(
                        ReviewField(
                            doc_ref=p["doc_id"],
                            doc_type=key[0],
                            field=key[1],
                            value=None,
                            page=None,
                            bbox=None,
                            reasons=reasons,
                        )
                    )
        return ReviewOut(
            case_ref=row.case_ref,
            page_frame=PAGE_FRAME,
            second_reading="not_stored",
            fields=fields,
        )

    @app.get("/cases/{case_ref}/status", response_model=CaseStatusOut, responses=_errors(404))
    def get_status(case_ref: str, session: DbSession) -> CaseStatusOut:
        status = snapshot(session, case_ref)
        if status is None:
            raise ApiError(404, "not_found", f"case {case_ref!r} not found")
        return status

    @app.get(
        "/cases/{case_ref}/events",
        responses={200: {"content": {"text/event-stream": {}}}, **_errors(404)},
    )
    def get_events(case_ref: str, request: Request) -> StreamingResponse:
        # No DbSession dependency: it could keep a connection checked out for the whole stream.
        # The 404 check uses its own short session, closed before the response is returned.
        with Session(request.app.state.engine) as session:
            _get_case(session, case_ref)
        return StreamingResponse(
            event_stream(request.app.state.engine, case_ref, timing, request.is_disconnected),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/cases/{case_ref}", response_model=CaseOut, responses=_errors(404))
    def get_case(case_ref: str, session: DbSession) -> CaseOut:
        return _case_out(session, _get_case(session, case_ref))

    @app.get("/cases/{case_ref}/findings", response_model=list[FindingOut], responses=_errors(404))
    def get_findings(case_ref: str, session: DbSession) -> list[FindingOut]:
        row = _get_case(session, case_ref)
        pages = DocumentRepository(session).pages_for_case(row.id)
        return [
            FindingOut(**f.to_dict(), evidence_boxes=evidence_boxes(f.evidence, pages))
            for f in FindingRepository(session).list_for_case(row.id)
        ]

    @app.get("/cases/{case_ref}/proposal", response_model=ProposalOut, responses=_errors(404))
    def get_proposal(case_ref: str, session: DbSession) -> ProposalOut:
        row = _get_case(session, case_ref)
        prop = _proposal_for(session, row)
        money = ProposalRepository(session).amounts(prop.id)
        return ProposalOut(
            case_ref=row.case_ref,
            facts=prop.facts,
            assumptions=prop.assumptions,
            open_questions=prop.open_questions,
            money={k: str(v) for k, v in money.items()},
            actions=[
                ActionOut(index=i, **{**a, "payload_hash": _payload_hash(a)})
                for i, a in enumerate(prop.actions)
            ],
            created_at=prop.created_at,
        )

    @app.post(
        "/cases/{case_ref}/approvals",
        status_code=201,
        response_model=ApprovalOut,
        responses=_errors(403, 404, 409, 422),
    )
    def create_approval(
        case_ref: str, body: ApprovalCreate, request: Request, session: DbSession
    ) -> ApprovalOut:
        row = _get_case(session, case_ref)
        if row.state not in _DECIDING:
            raise ApiError(409, "invalid_state", f"case is {row.state}, not awaiting approval")
        prop = _proposal_for(session, row)
        action = _action(prop, body.action_index)
        if body.payload_hash != _payload_hash(action):
            raise ApiError(409, "payload_mismatch", "payload_hash is not the hash of this payload")
        try:
            check_approver(
                action["action_type"],
                action["risk"],
                action["required_role"],
                body.role,
                body.licence_id,
            )
        except ApprovalError as e:
            raise ApiError(403, "forbidden", str(e)) from None
        approvals = ApprovalRepository(session)
        if approvals.get(prop.id, body.action_index) is not None:
            raise ApiError(409, "conflict", f"action {body.action_index} already has a decision")
        try:
            a = approvals.add(
                prop.id,
                body.action_index,
                approver=body.approver,
                role=body.role,
                decision=body.decision,
                payload_hash=body.payload_hash,
                licence_id=body.licence_id,
            )
            AuditRepository(session).append(
                row.id, body.approver, "approval", body.model_dump(mode="json")
            )
            _finish(session, row, prop, request.app.state.tools)
            session.commit()
        except IntegrityError:
            session.rollback()
            raise ApiError(409, "conflict", "action already has a decision") from None
        session.refresh(a)
        _signal_workflow(request.app.state.signaller, session, row)
        return _approval_out(a)

    @app.post(
        "/cases/{case_ref}/executions",
        status_code=201,
        response_model=ExecutionOut,
        responses={200: {"description": "Replay of a stored result"}, **_errors(404, 409, 422)},
    )
    def create_execution(
        case_ref: str,
        body: ExecutionCreate,
        key: Annotated[str, Header(alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY_PATTERN)],
        request: Request,
        response: Response,
        session: DbSession,
    ) -> ExecutionOut:
        row = _get_case(session, case_ref)
        execs = ExecutionRepository(session)
        prior = execs.by_key(key)
        if prior is not None:
            appr = session.get(ApprovalRow, prior.approval_id)
            prop = session.get(ProposalRow, appr.proposal_id)
            if (prop.case_id, appr.action_index, prior.payload_hash) != (
                row.id,
                body.action_index,
                body.payload_hash,
            ):
                raise ApiError(
                    409, "idempotency_key_reused", "Idempotency-Key was used for another request"
                )
            if prior.status != "applied":
                # Status unknown: never resend blindly; the status check comes first (M15).
                raise ApiError(409, "execution_in_progress", f"execution is {prior.status}")
            response.status_code = 200
            response.headers["Idempotent-Replayed"] = "true"
            return _execution_out(prior, appr)

        if row.state not in _DECIDING:
            raise ApiError(409, "invalid_state", f"case is {row.state}, not executing")
        prop = _proposal_for(session, row)
        action = _action(prop, body.action_index)
        appr = ApprovalRepository(session).get(prop.id, body.action_index)
        if appr is None or appr.decision != "approve":
            raise ApiError(409, "not_approved", f"action {body.action_index} is not approved")
        if body.payload_hash != appr.payload_hash or _payload_hash(action) != appr.payload_hash:
            raise ApiError(409, "payload_mismatch", "payload differs from the approved payload")
        if execs.for_approval(appr.id) is not None:
            raise ApiError(
                409, "already_executed", f"action {body.action_index} was already executed"
            )

        try:
            ex = execs.add_pending(
                appr.id, action["action_type"], action["target_system"], key, appr.payload_hash
            )
            if row.state == State.AWAITING_APPROVAL.value:
                _move(session, row, State.EXECUTING, "first approved action executing")
            session.commit()  # the pending row is durable before the write is sent
        except IntegrityError:
            session.rollback()
            raise ApiError(409, "conflict", "execution already recorded") from None

        audit = AuditRepository(session)
        tool_key = idempotency_key(row.case_ref, action["action_type"], action["payload"])
        result = run_write(
            request.app.state.tools,
            action["action_type"],
            action["payload"],
            tool_key,
            lambda err: audit.append(
                row.id, "api", "timeout", {"action": body.action_index, "error": err}
            ),
        )
        ex.status = "applied"
        ex.result = {"tool_status": result["status"], "ref": result["ref"], "tool_key": tool_key}
        audit.append(
            row.id,
            "api",
            "executed",
            {"action": body.action_index, "idempotency_key": key, **ex.result},
        )
        _finish(session, row, prop, request.app.state.tools)
        session.commit()
        session.refresh(ex)
        return _execution_out(ex, appr)

    return app


app = create_app(signaller=default_signaller(os.environ))
