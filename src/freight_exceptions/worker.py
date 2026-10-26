"""Run the case workflow worker, or start a case (M15.1, ADR-037).

    uv run --env-file .env python -m freight_exceptions.worker run
    uv run --env-file .env python -m freight_exceptions.worker start CASE-1 scenario_zxou8849202

Settings come from the environment and have no defaults (.env.example)."""

from __future__ import annotations

import argparse
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Optional

import sqlalchemy as sa
from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.worker import Worker

from .case_activities import CaseActivities
from .case_execute import DurableTarget, ExecuteActivities
from .case_workflow import CaseWorkflow
from .mcp_servers import terminal_server, tms_server
from .modelio import get_agent_backend
from .settings import DbSettings, SettingsError, TemporalSettings

ROOT = Path(__file__).resolve().parents[2]
# Design choice (ADR-037): the model call may take its own timeout plus this much to start and finish.
SUMMARISE_MARGIN_S = 10


def summarise_timeout_s(agent_timeout_s: int) -> int:
    return agent_timeout_s + SUMMARISE_MARGIN_S


async def start_case(
    client: Client,
    task_queue: str,
    case_ref: str,
    scenario: str,
    summarise_timeout: int,
    as_of: Optional[date] = None,
):
    """Workflow id = case_ref. A second workflow for the same case is refused, whether the first
    one is running or closed (REJECT_DUPLICATE + FAIL): WorkflowAlreadyStartedError."""
    return await client.start_workflow(
        "CaseWorkflow",
        {
            "case_ref": case_ref,
            "scenario": scenario,
            "as_of": as_of.isoformat() if as_of else None,
            "summarise_timeout_s": summarise_timeout,
        },
        id=case_ref,
        task_queue=task_queue,
        id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
    )


def build_worker(client: Client, task_queue: str, activities: CaseActivities, **options) -> Worker:
    return Worker(
        client,
        task_queue=task_queue,
        workflows=[CaseWorkflow],
        activities=activities.all(),
        activity_executor=ThreadPoolExecutor(max_workers=8),
        **options,
    )


def _records_dir() -> Path:
    value = os.environ.get("MCP_RECORDS_DIR", "")
    if not value:
        raise SettingsError("missing required environment variable: MCP_RECORDS_DIR")
    return Path(value)


async def _main(args: argparse.Namespace) -> None:
    ts = TemporalSettings.from_env()
    client = await Client.connect(ts.address)
    if args.cmd == "start":
        timeout = summarise_timeout_s(int(os.environ.get("AGENT_TIMEOUT_S", "0")) or _missing())
        h = await start_case(
            client, ts.task_queue, args.case_ref, args.scenario, timeout, args.as_of
        )
        print(f"started workflow {h.id}")
        return
    engine = sa.create_engine(DbSettings.from_env().sqlalchemy_url)
    records = _records_dir()
    activities = CaseActivities(
        engine,
        ROOT / "data",
        tms_server(records),
        terminal_server(records),
        get_agent_backend(os.environ),
        ExecuteActivities(engine, DurableTarget(lambda: engine)),
    )
    print(f"worker on {ts.address}, queue {ts.task_queue}")
    await build_worker(client, ts.task_queue, activities).run()


def _missing() -> int:
    raise SettingsError("missing required environment variable: AGENT_TIMEOUT_S")


def main() -> None:
    p = argparse.ArgumentParser(prog="freight_exceptions.worker")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    st = sub.add_parser("start")
    st.add_argument("case_ref")
    st.add_argument("scenario")
    st.add_argument("--as-of", type=date.fromisoformat, default=None)
    asyncio.run(_main(p.parse_args()))


if __name__ == "__main__":
    main()
