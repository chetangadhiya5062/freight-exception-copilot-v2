"""The rule that turns the approvals table into the case workflow's next move (M15.1, ADR-037).
Pure: no database, no Temporal. The caller passes the recomputed payload hash of every action."""

from __future__ import annotations


def decide(actions: list[dict], approvals: list[dict]) -> dict:
    """actions: {index, payload_hash} (hash recomputed from the stored payload).
    approvals: {action_index, decision, payload_hash, revoked}.

    A hash mismatch, a revoked approval or an approval for an unknown action escalates, whatever
    else is decided. Otherwise the case waits until every action has a decision; then it is
    `approved_pending_execution` if at least one is approved, else `rejected`."""
    if not actions:
        return _out("escalate", "proposal has no actions", 0, 0)
    by_index = {a["index"]: a["payload_hash"] for a in actions}
    for a in sorted(approvals, key=lambda x: x["action_index"]):
        i = a["action_index"]
        if i not in by_index:
            return _out("escalate", f"approval for unknown action {i}", 0, len(actions))
        if a["payload_hash"] != by_index[i]:
            return _out(
                "escalate",
                f"payload of action {i} differs from the approved payload hash",
                0,
                len(actions),
            )
        if a["revoked"]:
            return _out("escalate", f"approval of action {i} was revoked", 0, len(actions))
    decided = {a["action_index"] for a in approvals}
    n, total = len(decided), len(actions)
    if n < total:
        return _out("waiting", f"{n} of {total} actions decided", n, total)
    if any(a["decision"] == "approve" for a in approvals):
        return _out("approved_pending_execution", "every action decided", n, total)
    return _out("rejected", "every action rejected", n, total)


def _out(outcome: str, reason: str, decided: int, of: int) -> dict:
    return {"outcome": outcome, "reason": reason, "decided": decided, "of": of}
