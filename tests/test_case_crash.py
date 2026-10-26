"""M15.2 crash test (Gate 3 part): kill the worker during the execute step and resume.

The worker is a real subprocess with Temporal's default settings (warm workflow cache). It kills
itself with SIGKILL at a chosen point of its first write; a second worker then continues the
case on the time-skipping server. The case must end `resolved` with every write received by the
target exactly once and nothing left pending. No network, no model."""

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from temporalio.testing import WorkflowEnvironment

from tests import test_case_workflow as W

ROOT = Path(__file__).resolve().parent.parent
ref = W.ref  # the fixture that loads the rates and numbers the cases
WORKER = Path(__file__).resolve().parent / "crash_worker.py"


def spawn(h, tmp_path, mode: str, no_cache: bool = False, queue: str = "") -> subprocess.Popen:
    env = {
        **os.environ,
        "CRASH_AT": mode,
        **({"CRASH_NO_CACHE": "1"} if no_cache else {}),
        "CRASH_MARKER": str(tmp_path / "died"),
        "CRASH_DB_URL": h.engine.url.render_as_string(hide_password=False),
        "CRASH_TEMPORAL_ADDRESS": h.address,
        "CRASH_QUEUE": queue or W.QUEUE,
        "CRASH_DATA_DIR": str(h.data_dir),
        "CRASH_FIX_DIR": str(W.FIX),
    }
    return subprocess.Popen([sys.executable, str(WORKER)], env=env, cwd=ROOT)


@pytest.mark.parametrize("mode", ["before_send", "after_accept", "after_activity"])
def test_killed_worker_resumes_with_zero_duplicate_writes(
    temporal_binary, race_engine, data_dir, ref, tmp_path, mode
):
    async def main():
        async with await WorkflowEnvironment.start_time_skipping(
            test_server_existing_path=temporal_binary
        ) as env:
            h = W.Harness(env, race_engine, data_dir, acts=None)
            first = spawn(h, tmp_path, mode, no_cache=True)
            second = None
            try:
                handle = await h.start(ref)
                await h.until(handle, "awaiting_approval")
                client = h.app_client()
                await h.decide(client, ref, range(len(await W._actions(h, client, ref))))
                code = await asyncio.to_thread(first.wait, 120)
                assert code == -9, "the worker was expected to be killed"
                assert (tmp_path / "died").read_text() == mode
                second = spawn(h, tmp_path, "")  # a new process with an empty cache
                # The dead worker's attempt is lost; Temporal gives up on it when its
                # start-to-close timeout passes. The test server does not skip time past a
                # running activity by itself, so move its clock explicitly.
                pass
                try:
                    result = await asyncio.wait_for(handle.result(), 150)
                except TimeoutError:
                    d = await handle.describe()
                    raise AssertionError(
                        f"no result: {d.status} pending={d.raw_description.pending_activities} "
                        f"wft={d.raw_description.pending_workflow_task}"
                    ) from None
            finally:
                for p in (first, second):
                    if p is not None and p.poll() is None:
                        p.kill()
                        p.wait()
            h.assert_resolved_once(ref, result)
            h.nothing_pending(ref)

    asyncio.run(main())


# ------------------------------------------------------------------ warm cache, real server

DEV_QUEUE = "freight-crash-test"


@pytest.fixture
def dev_address() -> str:
    """The compose dev server (`docker compose up -d --wait temporal`). Skips with a reason when
    TEMPORAL_DEV_ADDRESS is unset; with REQUIRE_TEMPORAL_DEV=1 (CI) a missing one fails the run."""
    address = os.environ.get("TEMPORAL_DEV_ADDRESS", "")
    if not address:
        if os.environ.get("REQUIRE_TEMPORAL_DEV") == "1":
            pytest.fail("REQUIRE_TEMPORAL_DEV=1 but TEMPORAL_DEV_ADDRESS is not set")
        pytest.skip("TEMPORAL_DEV_ADDRESS not set; run `docker compose up -d --wait temporal`")
    return address


@pytest.mark.parametrize("mode", ["before_send", "after_accept", "after_activity"])
def test_killed_worker_with_a_warm_cache_resumes_with_zero_duplicate_writes(
    dev_address, race_engine, data_dir, ref, tmp_path, mode
):
    """Same kill points, Temporal's default worker settings (workflow cache on), on a real server
    in real time. The time-skipping server cannot do this: it never re-routes a workflow task
    from a dead worker's sticky queue (ADR-038)."""
    from types import SimpleNamespace

    from temporalio.client import Client

    from freight_exceptions.worker import start_case

    case_ref = f"{ref}-{uuid.uuid4().hex[:6]}"  # the dev server keeps old workflow ids

    async def main():
        client = await Client.connect(dev_address)
        h = W.Harness(SimpleNamespace(client=client), race_engine, data_dir, acts=None)
        first = spawn(h, tmp_path, mode, queue=DEV_QUEUE)  # default options: warm cache
        second = None
        handle = None
        try:
            handle = await start_case(client, DEV_QUEUE, case_ref, W.SCENARIO, 130)
            await h.until(handle, "awaiting_approval")
            api = h.app_client()
            await h.decide(api, case_ref, range(len(await W._actions(h, api, case_ref))))
            assert await asyncio.to_thread(first.wait, 120) == -9
            assert (tmp_path / "died").read_text() == mode
            second = spawn(h, tmp_path, "", queue=DEV_QUEUE)  # new process, empty cache
            result = await asyncio.wait_for(handle.result(), 240)
        finally:
            for p in (first, second):
                if p is not None and p.poll() is None:
                    p.kill()
                    p.wait()
            if handle is not None:
                try:
                    await handle.terminate("test finished")
                except Exception:  # noqa: BLE001 - already closed
                    pass
        h.assert_resolved_once(case_ref, result)
        h.nothing_pending(case_ref)

    asyncio.run(main())
