"""Append-only, hash-chained audit log. Each entry stores the SHA-256 of its
content plus the previous entry's hash, so any later edit breaks the chain."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

GENESIS = "0" * 64


def _default(o: Any):
    if isinstance(o, Decimal):
        return str(o)
    if hasattr(o, "isoformat"):
        return o.isoformat()
    if hasattr(o, "__dict__"):
        return o.__dict__
    return str(o)


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, path: Optional[Path] = None, clock=None):
        self.entries: list[dict] = []
        self.path = path
        self.clock = clock or (lambda: datetime.now(timezone.utc).isoformat())

    def append(self, case_id: str, actor: str, event: str, data: Any) -> dict:
        prev = self.entries[-1]["entry_hash"] if self.entries else GENESIS
        body = {
            "seq": len(self.entries) + 1,
            "ts": self.clock(),
            "case_id": case_id,
            "actor": actor,
            "event": event,
            "data_hash": sha256(canonical(data)),
            "data": json.loads(canonical(data)),
            "prev_hash": prev,
        }
        body["entry_hash"] = sha256(canonical({k: v for k, v in body.items() if k != "data"}))
        self.entries.append(body)
        if self.path:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(canonical(body) + "\n")
        return body

    def verify(self) -> tuple[bool, Optional[int]]:
        prev = GENESIS
        for e in self.entries:
            if e["prev_hash"] != prev or e["data_hash"] != sha256(canonical(e["data"])):
                return False, e["seq"]
            expect = sha256(
                canonical({k: v for k, v in e.items() if k not in ("data", "entry_hash")})
            )
            if e["entry_hash"] != expect:
                return False, e["seq"]
            prev = e["entry_hash"]
        return True, None
