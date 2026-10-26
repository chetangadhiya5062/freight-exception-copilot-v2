"""A case workflow worker that kills itself (SIGKILL) at a chosen point of the first write.

Used only by test_case_crash.py. Default Temporal worker settings, so the workflow cache is warm.
Settings come from the environment; the model is a scripted fake and the target is the durable
mock target in Postgres.

    CRASH_AT = before_send    inside the target, before it applied anything
               after_accept   inside the target, after it committed, before our database knew
               after_activity after the activity recorded everything, before Temporal heard
               (empty)        never; a normal worker"""

import asyncio
import json
import os
import re
import signal
import sys
from pathlib import Path

import sqlalchemy as sa
from temporalio import activity
from temporalio.client import Client

from freight_exceptions.case_activities import CaseActivities
from freight_exceptions.case_execute import DurableTarget, ExecuteActivities
from freight_exceptions.mcp_servers import terminal_server, tms_server
from freight_exceptions.modelio import FakeBackend
from freight_exceptions.worker import build_worker

MODE = os.environ.get("CRASH_AT", "")
MARKER = Path(os.environ["CRASH_MARKER"])


def die() -> None:
    """Once only: the marker file says a worker already died."""
    if MODE and not MARKER.exists():
        MARKER.write_text(MODE)
        os.kill(os.getpid(), signal.SIGKILL)


class KillingTarget(DurableTarget):
    def execute(self, action_type, payload, idem_key):
        if MODE == "before_send":
            die()
        result = super().execute(action_type, payload, idem_key)
        if MODE == "after_accept":
            die()
        return result


class KillingExecute(ExecuteActivities):
    @activity.defn(name="execute_action")
    def execute_action(self, item):
        out = ExecuteActivities.execute_action(self, item)
        if MODE == "after_activity":
            die()
        return out


def pick_all(request) -> str:
    ids = re.findall(r"^(F\d+):", request.prompt_text, re.M)
    return json.dumps(
        {
            "fact_ids": ids,
            "hypotheses": [
                {"text": "The yard queue may have slowed the pickup", "would_check": "the gate log"}
            ],
        }
    )


async def main() -> None:
    engine = sa.create_engine(os.environ["CRASH_DB_URL"])
    fixtures = Path(os.environ["CRASH_FIX_DIR"])
    execute = KillingExecute(engine, KillingTarget(lambda: engine))
    acts = CaseActivities(
        engine,
        Path(os.environ["CRASH_DATA_DIR"]),
        tms_server(fixtures),
        terminal_server(fixtures),
        FakeBackend(nav_fn=pick_all),
        execute,
    )
    client = await Client.connect(os.environ["CRASH_TEMPORAL_ADDRESS"])
    # Default options (warm workflow cache) unless the test asks for none.
    options = {"max_cached_workflows": 0} if os.environ.get("CRASH_NO_CACHE") else {}
    worker = build_worker(client, os.environ["CRASH_QUEUE"], acts, **options)
    print("worker ready", flush=True)
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
