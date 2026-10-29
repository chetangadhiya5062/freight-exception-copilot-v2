"""Tell a running case workflow that an approval was decided (M15.1, ADR-037).

The signal carries no data: it only wakes the workflow, which re-reads the approvals table. A lost
signal is therefore harmless (the workflow also re-checks on a timer). One attempt, no retry."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import timedelta
from typing import Optional, Protocol

from temporalio.client import Client

SIGNAL_NAME = "approval_decided"
# Design choice (ADR-037): the API must not hang on the workflow server; the timer is the fallback.
SIGNAL_TIMEOUT_S = 5


class Signaller(Protocol):
    def __call__(self, case_ref: str) -> None: ...


class TemporalSignaller:
    """Sync, because the API endpoints are sync (they run in a thread pool)."""

    def __init__(self, address: str, timeout_s: int = SIGNAL_TIMEOUT_S):
        self.address = address
        self.timeout_s = timeout_s

    def __call__(self, case_ref: str) -> None:
        asyncio.run(self._send(case_ref))

    async def _send(self, case_ref: str) -> None:
        client = await asyncio.wait_for(Client.connect(self.address), self.timeout_s)
        handle = client.get_workflow_handle(case_ref)
        await handle.signal(SIGNAL_NAME, rpc_timeout=timedelta(seconds=self.timeout_s))


def default_signaller(env: Mapping[str, str]) -> Optional[Signaller]:
    """The signaller of the default app (ADR-041): Temporal when TEMPORAL_ADDRESS is set, else none."""
    address = env.get("TEMPORAL_ADDRESS", "")
    return TemporalSignaller(address) if address else None
