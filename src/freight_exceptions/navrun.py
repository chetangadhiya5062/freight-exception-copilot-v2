"""The M11.1 navigation trial (ADR-027): the LLM navigator on 10 rulings, one run, one log.

The 10 rulings are picked by a seed written down before the run. The log holds each step's
offered codes, choices, dropped children, errors, legal-note ids and model call (tokens, seconds,
prompt version), and each ruling's candidate paths. It does not hold the correct code and no
accuracy: that is M11.2's job.

    python -m freight_exceptions.navrun trial --tree T --rulings R --out FILE
    python -m freight_exceptions.navrun check --run FILE --rulings R

Exit codes: 0 ok, 1 check failed, 2 bad input or the out file exists, 3 backend unavailable."""

from __future__ import annotations

import argparse
import json
import os
import random
from datetime import date
from pathlib import Path
from typing import Any, Optional

from .modelio import (
    CAUTIOUS_CHARS_PER_TOKEN,
    NAV_OUTPUT_RESERVE,
    OPTIMISTIC_CHARS_PER_TOKEN,
    BackendError,
    BackendUnavailable,
    NavBackend,
    get_nav_backend,
)
from .rulings import Ruling, load
from .settings import SettingsError
from .tariff_tree import (
    DEFAULT_MIN_SCORE,
    NAV_PROMPT,
    NAV_VERSION,
    NOTE_CHAR_BUDGET,
    LLMNavigator,
    Node,
    ProductFacts,
    Step,
    load_legal_notes,
    load_tree,
    search,
)

RULE = "nav-trial-v1"
# Written down before the first run (ADR-027); never changed after seeing outputs
NAV_TRIAL_SEED = 1101
NAV_TRIAL_SIZE = 10
BEAM = 2
MAX_CANDIDATES = 3
FORBIDDEN_KEYS = ("hts_code", "correct", "truth", "accuracy", "top1", "top3")


def trial_sample(records: list[Ruling]) -> list[Ruling]:
    ordered = sorted(records, key=lambda r: r.ruling)
    picks = random.Random(NAV_TRIAL_SEED).sample(ordered, NAV_TRIAL_SIZE)
    return sorted(picks, key=lambda r: r.ruling)


def constants() -> dict[str, Any]:
    return {
        "nav_version": NAV_VERSION,
        "rule": RULE,
        "sample_seed": NAV_TRIAL_SEED,
        "sample_size": NAV_TRIAL_SIZE,
        "beam": BEAM,
        "max_candidates": MAX_CANDIDATES,
        "min_score": DEFAULT_MIN_SCORE,
        "note_char_budget": NOTE_CHAR_BUDGET,
        "output_reserve_tokens": NAV_OUTPUT_RESERVE,
        "cautious_chars_per_token": CAUTIOUS_CHARS_PER_TOKEN,
        "optimistic_chars_per_token": OPTIMISTIC_CHARS_PER_TOKEN,
        "prompt_version": NAV_PROMPT,
    }


# The constants each navigator version was run with. A log declares its version in
# `constants.nav_version`; a log without one is nav-v1 (the M11.1 file).
NAV_V1_CONSTANTS: dict[str, Any] = {
    "rule": RULE,
    "sample_seed": 1101,
    "sample_size": 10,
    "beam": 2,
    "max_candidates": 3,
    "min_score": 0.5,
    "note_char_budget": 16000,
    "output_reserve_tokens": 1024,
    "cautious_chars_per_token": 3.0,
    "optimistic_chars_per_token": 6.0,
    "prompt_version": "tree_nav/v2",
}


def constants_for(version: str) -> Optional[dict[str, Any]]:
    if version == "nav-v1":
        return dict(NAV_V1_CONSTANTS)
    if version == NAV_VERSION:
        return constants()
    return None


def step_record(step: Step) -> dict[str, Any]:
    return {
        "parent": step.parent,
        "offered": step.offered,
        "choices": [
            {"code": c.node.code, "score": c.score, "reason": c.reason} for c in step.choices
        ],
        "dropped": [[code, score] for code, score in step.dropped],
        "truncated": [[code, score] for code, score in step.truncated],
        "error": step.error,
        "notes_sent": step.notes_sent,
        "notes_omitted": step.notes_omitted,
        "call": step.call,
    }


def outcome(candidates: list, steps: list[dict[str, Any]]) -> str:
    if candidates:
        return "candidates"
    return "step_error" if any(s["error"] for s in steps) else "no_candidate"


def totals(steps: list[dict[str, Any]]) -> dict[str, Any]:
    calls = [s["call"] for s in steps if s["call"]]
    return {
        "steps": len(steps),
        "step_errors": sum(1 for s in steps if s["error"]),
        "dropped_children": sum(len(s["dropped"]) for s in steps),
        "truncated_children": sum(len(s["truncated"]) for s in steps),
        "notes_omitted_steps": sum(1 for s in steps if s["notes_omitted"]),
        "tokens_in": sum(c["tokens_in"] or 0 for c in calls),
        "tokens_in_missing": sum(1 for c in calls if c["tokens_in"] is None),
        "tokens_in_est": sum(c["tokens_in_est"] or 0 for c in calls),
        "tokens_in_partial_steps": sum(1 for c in calls if c["tokens_in_partial"]),
        "tokens_out": sum(c["tokens_out"] or 0 for c in calls),
        "seconds": f"{sum(float(c['seconds']) for c in calls):.3f}",
    }


def navigate_rulings(
    backend: NavBackend,
    root: Node,
    legal_notes: dict[str, str],
    picks: list[Ruling],
    consts: dict[str, Any],
) -> dict[str, Any]:
    """One search per ruling, description and date only. BackendUnavailable propagates and
    aborts (ADR-022). Shared by the M11.1 trial and the M11.2 run."""
    nav = LLMNavigator(backend, legal_notes=legal_notes)
    out = []
    for r in picks:
        res = search(
            root,
            ProductFacts(r.description),
            navigator=nav,
            beam=BEAM,
            max_candidates=MAX_CANDIDATES,
            as_of=date.fromisoformat(r.date),
        )
        steps = [step_record(s) for s in res.steps]
        out.append(
            {
                "ruling": r.ruling,
                "date": r.date,
                "outcome": outcome(res.candidates, steps),
                "candidates": [
                    {
                        "code": c.code,
                        "score": c.score,
                        "path": [[code, reason] for code, reason in c.path],
                    }
                    for c in res.candidates
                ],
                "steps": steps,
                "totals": totals(steps),
            }
        )
    all_steps = [s for r in out for s in r["steps"]]
    return {
        "constants": consts,
        "nav_config": backend.nav_config(),
        "prompt_sha256": nav.prompt_sha256,
        "sample": [r["ruling"] for r in out],
        "outcomes": {
            k: sum(1 for r in out if r["outcome"] == k)
            for k in ("candidates", "no_candidate", "step_error")
        },
        "totals": totals(all_steps),
        "rulings": out,
    }


def run_trial(
    backend: NavBackend, root: Node, legal_notes: dict[str, str], records: list[Ruling]
) -> dict[str, Any]:
    return navigate_rulings(backend, root, legal_notes, trial_sample(records), constants())


def dumps(run: dict[str, Any]) -> str:
    return json.dumps(run, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _keys(obj: Any) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


def check_run(run: dict[str, Any], records: list[Ruling]) -> list[str]:
    """The M11.1 gate: 10 sampled rulings, each with its path or its recorded failure, and
    tokens logged on every model step."""
    errors = []
    want = [r.ruling for r in trial_sample(records)]
    if run.get("sample") != want:
        errors.append(f"sample {run.get('sample')} is not the seeded sample {want}")
    rulings = run.get("rulings", [])
    if [r.get("ruling") for r in rulings] != want:
        errors.append("rulings in the log differ from the sample")
    declared = (run.get("constants") or {}).get("nav_version", "nav-v1")
    want_constants = constants_for(declared)
    if want_constants is None:
        errors.append(f"unknown navigator version {declared!r}")
    elif run.get("constants") != want_constants:
        errors.append(f"constants differ from the ones fixed for {declared}")
    for bad in sorted(set(FORBIDDEN_KEYS) & _keys(run)):
        errors.append(f"the log must not hold {bad!r} (no accuracy in M11.1)")
    for r in rulings:
        rid = r.get("ruling")
        steps = r.get("steps", [])
        if not steps:
            errors.append(f"{rid}: no steps")
        for i, s in enumerate(steps):
            call = s.get("call")
            if call is None:
                errors.append(f"{rid} step {i}: no call record")
            elif call.get("nav_version", "nav-v1") != declared:
                errors.append(f"{rid} step {i}: call nav_version is not {declared}")
            elif call["tokens_in"] is None and not (s["error"] or "").startswith("prompt too long"):
                errors.append(f"{rid} step {i}: no tokens_in and no guard error")
            elif call["tokens_out"] is None and not (s["error"] or "").startswith(
                "prompt too long"
            ):
                errors.append(f"{rid} step {i}: no tokens_out and no guard error")
        if r.get("outcome") != outcome(r.get("candidates", []), steps):
            errors.append(f"{rid}: outcome does not match its candidates and steps")
        for c in r.get("candidates", []):
            if not c["path"]:
                errors.append(f"{rid}: candidate {c['code']} has no path")
    return errors


def summary(run: dict[str, Any]) -> str:
    t = run["totals"]
    return (
        f"rulings {len(run['rulings'])}  outcomes {json.dumps(run['outcomes'], sort_keys=True)}\n"
        f"steps {t['steps']}  step errors {t['step_errors']}  dropped children "
        f"{t['dropped_children']}  truncated children {t.get('truncated_children', 0)}  steps without notes (over budget) {t['notes_omitted_steps']}\n"
        f"tokens in {t['tokens_in']} (missing {t['tokens_in_missing']}, estimate "
        f"{t['tokens_in_est']}, partial steps {t['tokens_in_partial_steps']})  "
        f"tokens out {t['tokens_out']}  seconds {t['seconds']}"
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def main(argv: Optional[list[str]] = None, backend: Optional[NavBackend] = None) -> int:
    ap = argparse.ArgumentParser(description="LLM navigator trial on 10 seeded rulings (M11.1)")
    sub = ap.add_subparsers(dest="command", required=True)
    tr = sub.add_parser("trial")
    tr.add_argument("--tree", default="data/tariff_tree_subset.json")
    tr.add_argument("--rulings", default="data/rulings/cbp_v1.jsonl")
    tr.add_argument("--out", required=True)
    ch = sub.add_parser("check")
    ch.add_argument("--run", required=True)
    ch.add_argument("--rulings", default="data/rulings/cbp_v1.jsonl")
    args = ap.parse_args(argv)
    try:
        records, errors = load(Path(args.rulings))
    except Exception as e:  # missing file
        print(f"error: {e}")
        return 2
    if errors:
        print("\n".join(f"error: {e}" for e in errors[:10]))
        return 2
    if args.command == "check":
        try:
            run = json.loads(Path(args.run).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"error: {e}")
            return 2
        problems = check_run(run, records)
        for p in problems:
            print(f"FAIL: {p}")
        print(summary(run) if not problems else f"{len(problems)} problem(s)")
        print("gate: " + ("MET" if not problems else "NOT MET"))
        return 1 if problems else 0
    out = Path(args.out)
    if out.exists():
        print(f"error: {out} exists; the trial runs once (use a new --out)")
        return 2
    try:
        backend = backend or get_nav_backend(os.environ)
        run = run_trial(backend, load_tree(args.tree), load_legal_notes(args.tree), records)
    except SettingsError as e:
        print(f"error: {e}")
        return 2
    except (BackendUnavailable, BackendError) as e:
        print(f"error: backend: {e}")
        print("nothing was written; no step was retried")
        return 3
    _write(out, dumps(run))
    print(summary(run))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
