"""HTTP API (FastAPI) over the Postgres repositories.

    uv run uvicorn freight_exceptions.api:app

POST /cases runs the read-only investigation of a synthetic scenario from data/ and stores
the case, its findings and the audit entries. Rates come from the `rates` table; a missing
rate escalates the case, never a fallback. Every error has the shape of ErrorOut."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Optional

import sqlalchemy as sa
from fastapi import Depends, FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from .orm import CaseRow, FindingRow
from .repositories import AuditRepository, CaseRepository, FindingRepository, RateRepository
from .schemas import CaseCreate, CaseOut, ErrorOut, FindingOut
from .settings import DbSettings
from .workflow import Case, investigate, load_scenario

ROOT = Path(__file__).resolve().parents[2]
EXCEPTION_TYPE = "CUSTOMS_HOLD"

_STATUS_CODES = {404: "not_found", 405: "method_not_allowed", 409: "conflict"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def _error(status: int, code: str, message: str, details: Optional[list] = None) -> JSONResponse:
    body = ErrorOut(error={"code": code, "message": message, "details": details or []})
    return JSONResponse(status_code=status, content=jsonable_encoder(body))


def _errors(*statuses: int) -> dict:
    return {s: {"model": ErrorOut} for s in statuses}


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as s:
        yield s


DbSession = Annotated[Session, Depends(get_session)]


def _case_out(session: Session, row: CaseRow) -> CaseOut:
    count = session.scalar(
        sa.select(sa.func.count()).select_from(FindingRow).where(FindingRow.case_id == row.id)
    )
    return CaseOut(
        case_ref=row.case_ref,
        container_no=row.container_no,
        state=row.state,
        finding_count=count,
        created_at=row.created_at,
    )


def _get_case(session: Session, case_ref: str) -> CaseRow:
    row = CaseRepository(session).get(case_ref)
    if row is None:
        raise ApiError(404, "not_found", f"case {case_ref!r} not found")
    return row


def create_app(data_dir: Path = ROOT / "data") -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = sa.create_engine(DbSettings.from_env().sqlalchemy_url)
        yield
        app.state.engine.dispose()

    app = FastAPI(
        title="Freight Exception Copilot API",
        version="0.1.0",
        lifespan=lifespan,
        responses=_errors(422),
    )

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
        case = Case(body.case_ref, sc["shipment"]["container_no"], EXCEPTION_TYPE)
        investigate(
            case, sc, RateRepository(session).table(), data_dir / "tariff_tree_subset.json", as_of
        )

        row = cases.add(body.case_ref, case.state.value, case.container_no)
        findings = FindingRepository(session)
        for f in case.findings:
            findings.add(row.id, f)
        audit = AuditRepository(session)
        audit.append(
            row.id,
            "api",
            "case_created",
            {"case_ref": body.case_ref, "scenario": body.scenario, "as_of": as_of.isoformat()},
        )
        for e in case.audit.entries:
            audit.append(row.id, e["actor"], e["event"], e["data"])
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise ApiError(409, "conflict", f"case {body.case_ref!r} already exists") from None
        session.refresh(row)
        response.headers["Location"] = f"/cases/{row.case_ref}"
        return _case_out(session, row)

    @app.get("/cases/{case_ref}", response_model=CaseOut, responses=_errors(404))
    def get_case(case_ref: str, session: DbSession) -> CaseOut:
        return _case_out(session, _get_case(session, case_ref))

    @app.get("/cases/{case_ref}/findings", response_model=list[FindingOut], responses=_errors(404))
    def get_findings(case_ref: str, session: DbSession) -> list[FindingOut]:
        row = _get_case(session, case_ref)
        return [FindingOut(**f.to_dict()) for f in FindingRepository(session).list_for_case(row.id)]

    return app


app = create_app()
