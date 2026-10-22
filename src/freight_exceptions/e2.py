"""E2 (M11.2, ADR-028): the frozen LLM navigator on all 83 CBP rulings, scored next to the
keyword, BM25 and vector baselines, with the Gate 2 decision.

    python -m freight_exceptions.e2 run --out results/m11_e2_nav.json     (needs Ollama)
    python -m freight_exceptions.e2 check --nav results/m11_e2_nav.json
    python -m freight_exceptions.e2 report --nav results/m11_e2_nav.json  (needs Postgres, no model call)

The run log holds the navigator's steps and candidates and no correct code. The report adds the
truth, so the accuracy lives only there. Exit codes: 0 ok, 1 check or consistency failure, 2 bad
input or the out file exists, 3 backend unavailable."""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import time
from collections import Counter
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Optional

import sqlalchemy as sa

from . import navrun
from .modelio import (
    BackendError,
    BackendUnavailable,
    NavBackend,
    api_cost_usd,
    get_nav_backend,
)
from .retrieval import (
    ALL_METHODS,
    _counts,
    _pct,
    leaf_documents,
    rank_bm25,
    rank_keyword,
    rank_vector,
    top_k_hit,
)
from .rulings import Ruling, load
from .settings import DbSettings, SettingsError
from .tariff_tree import Node, load_legal_notes, load_tree

RULE = "e2-run-v1"
RESULTS_STEM = "m11_e2"
NAV_LOG = "results/m11_e2_nav.json"
# Written down in ADR-028 before the run
PINS = {
    "model": "qwen3:4b-instruct-2507-q4_K_M",
    "model_digest_prefix": "0edcdef34593",
    "prompt_sha256_prefix": "188be7003246",
}
FAIL_SEED = 1102
FAIL_SIZE = 10
BASELINES = ("keyword", "bm25", "vector")
METHODS = ALL_METHODS + ("navigator",)
ENTRY_KEYS = {"ruling", "date", "outcome", "candidates", "steps", "totals"}
REASON_CHARS = 160
SMALL_HEADING = 10


class PinMismatch(Exception):
    """The model, digest or prompt is not the one ADR-028 fixed."""


class ReportError(Exception):
    """The report's inputs disagree with the committed ones."""


def e2_constants() -> dict[str, Any]:
    c = navrun.constants()
    c.pop("sample_seed")
    c.pop("sample_size")
    c["rule"] = RULE
    return c


# ---------------------------------------------------------------- the run


def run(
    backend: NavBackend,
    root: Node,
    legal_notes: dict[str, str],
    records: list[Ruling],
    pins: dict[str, str] = PINS,
) -> dict[str, Any]:
    """One search per ruling. BackendUnavailable propagates; a pin mismatch raises PinMismatch
    before anything is returned, so nothing is written."""
    cfg = backend.nav_config()
    if cfg.get("model") != pins["model"]:
        raise PinMismatch(f"model {cfg.get('model')!r} is not {pins['model']!r}")
    ordered = sorted(records, key=lambda r: r.ruling)
    seconds = {}
    for name, rank in (("keyword", rank_keyword), ("bm25", rank_bm25)):
        t0 = time.perf_counter()
        for r in ordered:
            rank(root, r.description, date.fromisoformat(r.date))
        seconds[name] = f"{time.perf_counter() - t0:.3f}"
    log = navrun.navigate_rulings(backend, root, legal_notes, ordered, e2_constants())
    log["rule"] = RULE
    log["pins"] = dict(pins)
    log["baseline_seconds"] = seconds
    problems = [p for p in check_log(log, records, pins) if p.startswith("pin:")]
    if problems:
        raise PinMismatch("; ".join(problems))
    return log


def check_log(log: dict[str, Any], records: list[Ruling], pins: dict[str, str] = PINS) -> list[str]:
    errors = []
    want = sorted(r.ruling for r in records)
    if log.get("rule") != RULE:
        errors.append(f"rule is not {RULE}")
    if log.get("sample") != want:
        errors.append("sample is not all rulings, sorted")
    rulings = log.get("rulings", [])
    if [r.get("ruling") for r in rulings] != want:
        errors.append("rulings in the log differ from the 83")
    if log.get("constants") != e2_constants():
        errors.append("constants differ from the ones fixed for nav-v2")
    if not str(log.get("prompt_sha256", "")).startswith(pins["prompt_sha256_prefix"]):
        errors.append("pin: prompt sha256 is not the pinned one")
    if log.get("nav_config", {}).get("model") != pins["model"]:
        errors.append("pin: model is not the pinned one")
    for bad in sorted(set(navrun.FORBIDDEN_KEYS) & navrun._keys(log)):
        errors.append(f"the log must not hold {bad!r}")
    for r in rulings:
        rid = r.get("ruling")
        if set(r) != ENTRY_KEYS:
            errors.append(f"{rid}: entry keys are {sorted(r)}")
        steps = r.get("steps", [])
        if not steps:
            errors.append(f"{rid}: no steps")
        for i, s in enumerate(steps):
            call = s.get("call")
            if call is None:
                errors.append(f"{rid} step {i}: no call record")
                continue
            if call.get("nav_version") != navrun.NAV_VERSION:
                errors.append(f"{rid} step {i}: call nav_version is not {navrun.NAV_VERSION}")
            if not str(call.get("model_digest", "")).startswith(pins["model_digest_prefix"]):
                errors.append(f"pin: {rid} step {i}: model digest is not the pinned one")
        if r.get("outcome") != navrun.outcome(r.get("candidates", []), steps):
            errors.append(f"{rid}: outcome does not match its candidates and steps")
    return errors


# ---------------------------------------------------------------- analysis helpers


def error_kind(msg: Optional[str]) -> Optional[str]:
    if not msg:
        return None
    if msg.startswith("code not offered"):
        return "code not offered"
    if msg.startswith("code named twice"):
        return "code named twice"
    if msg.startswith("answer failed the schema"):
        return "answer failed the schema"
    if msg.startswith("backend error"):
        return "backend error"
    if msg.startswith("prompt too long"):
        return "prompt too long (guard)"
    if re.match(r"\d+ children named, at most", msg):
        return "more children than the beam (nav-v1)"
    return "other"


def error_kinds(steps: list[dict[str, Any]]) -> dict[str, int]:
    return dict(sorted(Counter(error_kind(s["error"]) for s in steps if s["error"]).items()))


def truth_path(root: Node, code: str) -> Optional[list[str]]:
    """Node codes from the root to the leaf `code`."""
    if root.code == code:
        return [root.code]
    for c in root.children:
        sub = truth_path(c, code)
        if sub:
            return [root.code] + sub
    return None


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= REASON_CHARS else text[: REASON_CHARS - 3] + "..."


def first_divergence(path: list[str], steps: list[dict[str, Any]]) -> dict[str, Any]:
    """The first step on the true path whose choices do not include the true child."""
    by_parent = {s["parent"]: s for s in steps}
    for i in range(len(path) - 1):
        parent, nxt = path[i], path[i + 1]
        st = by_parent.get(parent)
        if st is None:
            return {
                "class": "never visited",
                "parent": parent,
                "detail": "an earlier branch was cut",
            }
        base = {
            "parent": parent,
            "true_child": nxt,
            "notes_omitted": st["notes_omitted"],
            "chosen": [[c["code"], c["score"], _clip(c["reason"])] for c in st["choices"]],
        }
        if st["error"]:
            return {**base, "class": "step error", "detail": error_kind(st["error"])}
        if nxt not in st["offered"]:
            return {**base, "class": "not offered", "detail": "rejected by date or constraint"}
        if any(c["code"] == nxt for c in st["choices"]):
            continue
        for key, label in (("dropped", "dropped by min_score"), ("truncated", "cut by the beam")):
            for code, score in st[key]:
                if code == nxt:
                    return {**base, "class": label, "detail": f"score {score}"}
        return {**base, "class": "offered, not named", "detail": ""}
    return {
        "class": "true leaf reached, not in top 3",
        "parent": path[-2] if len(path) > 1 else path[0],
        "detail": "outranked or cut after the choice",
    }


def sec(total: Any, n: int, places: str) -> Optional[str]:
    return str((Decimal(str(total)) / n).quantize(Decimal(places), ROUND_HALF_UP))


# ---------------------------------------------------------------- the report


def stored_vector_rankings(
    conn: sa.Connection, root: Node, records: list[Ruling], digest: str
) -> dict[str, list[str]]:
    """Rank from the vectors M10.2 stored; no model call. Every ruling must have a vector."""
    have = conn.execute(
        sa.text("SELECT count(*) FROM query_embeddings WHERE model_digest = :d"), {"d": digest}
    ).scalar_one()
    if have < len(records):
        raise ReportError(f"only {have} stored query vectors for digest {digest[:12]}")
    return {
        r.ruling: rank_vector(
            conn,
            digest,
            r.ruling,
            [d.code for d in leaf_documents(root, date.fromisoformat(r.date))],
        )
        for r in records
    }


def build_report(
    root: Node,
    records: list[Ruling],
    nav: dict[str, Any],
    m10: dict[str, Any],
    e1: dict[str, Any],
    trial_v1: dict[str, Any],
    trial_v2: dict[str, Any],
    vector_ranked: dict[str, list[str]],
) -> dict[str, Any]:
    entries = {r["ruling"]: r for r in nav["rulings"]}
    trial_ids = {r.ruling for r in navrun.trial_sample(records)}
    rows = []
    for r in sorted(records, key=lambda x: x.ruling):
        day = date.fromisoformat(r.date)
        rows.append(
            {
                "ruling": r.ruling,
                "code": r.hts_code,
                "date": r.date,
                "reachable": r.hts_code in {d.code for d in leaf_documents(root, day)},
                "ranked": {
                    "keyword": rank_keyword(root, r.description, day),
                    "bm25": rank_bm25(root, r.description, day),
                    "vector": vector_ranked[r.ruling],
                    "navigator": [c["code"] for c in entries[r.ruling]["candidates"]],
                },
            }
        )
    sets = {
        "all": rows,
        "held-out": [r for r in rows if r["ruling"] not in trial_ids],
        "reachable": [r for r in rows if r["reachable"]],
    }
    methods = {m: {k: _counts(v, m) for k, v in sets.items()} for m in METHODS}
    for m in BASELINES:  # the baselines must be the committed M10 ones
        for k in ("all", "reachable"):
            if methods[m][k] != m10["methods"][m][k]:
                raise ReportError(f"{m} ({k}) differs from results/m10_baselines.json")
    headings = sorted({r["code"][:4] for r in rows})
    per_heading = {
        h: {
            "n": sum(r["code"][:4] == h for r in rows),
            **{m: _counts([r for r in rows if r["code"][:4] == h], m) for m in METHODS},
        }
        for h in headings
    }
    gate = gate_decision(methods, sets)
    steps = [s for r in nav["rulings"] for s in r["steps"]]
    n = len(rows)
    return {
        "rule": RULE,
        "rulings": n,
        "held_out": len(sets["held-out"]),
        "trial_rulings": sorted(trial_ids),
        "navigator": {
            "nav_version": nav["constants"]["nav_version"],
            "constants": nav["constants"],
            "nav_config": nav["nav_config"],
            "prompt_sha256": nav["prompt_sha256"],
        },
        "methods": methods,
        "per_heading": per_heading,
        "cost_latency": cost_latency(nav, m10, n),
        "limits": limits(root, rows, nav, steps, trial_ids, trial_v1, trial_v2),
        "failures": failures(root, rows, entries, trial_ids),
        "gate": {**gate, "e1": e1_summary(e1)},
    }


def gate_decision(methods: dict[str, Any], sets: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    def hits(m: str, key: str, metric: str = "top3_10") -> int:
        return methods[m][key][metric]["hits"]

    best = min(
        BASELINES, key=lambda m: (-hits(m, "all"), -hits(m, "all", "top3_6"), BASELINES.index(m))
    )
    out: dict[str, Any] = {"best_baseline": best, "sets": {}}
    for key in ("all", "held-out"):
        rs = sets[key]
        nav_hit = [top_k_hit(r["ranked"]["navigator"], r["code"], 3, 10) for r in rs]
        base_hit = [top_k_hit(r["ranked"][best], r["code"], 3, 10) for r in rs]
        out["sets"][key] = {
            "navigator_top3_10": hits("navigator", key),
            "best_baseline_top3_10": hits(best, key),
            "both": sum(a and b for a, b in zip(nav_hit, base_hit, strict=True)),
            "only_navigator": sum(a and not b for a, b in zip(nav_hit, base_hit, strict=True)),
            "only_baseline": sum(b and not a for a, b in zip(nav_hit, base_hit, strict=True)),
            "neither": sum(not a and not b for a, b in zip(nav_hit, base_hit, strict=True)),
        }
    kept = all(s["navigator_top3_10"] > s["best_baseline_top3_10"] for s in out["sets"].values())
    out["navigator"] = "kept" if kept else "dropped"
    out["classifier_for_later_steps"] = "navigator" if kept else best
    return out


def e1_summary(e1: dict[str, Any]) -> dict[str, Any]:
    cand, base = e1["candidate"], e1["baseline"]
    c, b = cand["overall"]["norm_accuracy"], base["overall"]["norm_accuracy"]
    return {
        "candidate": f"{cand['backend']} {cand['model']}",
        "baseline": base["backend"],
        "candidate_norm_accuracy": c,
        "baseline_norm_accuracy": b,
        "candidate_f1": cand["f1_normalised"]["f1"],
        "baseline_f1": base["f1_normalised"]["f1"],
        "decision": "candidate kept" if Decimal(c) > Decimal(b) else "candidate dropped",
    }


def cost_latency(nav: dict[str, Any], m10: dict[str, Any], n: int) -> dict[str, Any]:
    t = nav["totals"]
    backend = next(s["call"]["backend"] for r in nav["rulings"] for s in r["steps"] if s["call"])
    vm = m10["vector_model"]
    return {
        "queries": n,
        "keyword": {
            "model_tokens": "0",
            "seconds_total": nav["baseline_seconds"]["keyword"],
            "seconds_per_query": sec(nav["baseline_seconds"]["keyword"], n, "0.0001"),
            "api_cost_usd": "0",
        },
        "bm25": {
            "model_tokens": "0",
            "seconds_total": nav["baseline_seconds"]["bm25"],
            "seconds_per_query": sec(nav["baseline_seconds"]["bm25"], n, "0.0001"),
            "api_cost_usd": "0",
        },
        "vector": {
            "model_tokens": vm["embed_tokens_per_query_mean"],
            "seconds_total": None,
            "seconds_per_query": None,
            "api_cost_usd": vm["api_cost_usd"],
        },
        "navigator": {
            "model_tokens": f"{sec(t['tokens_in'], n, '0.1')} in / {sec(t['tokens_out'], n, '0.1')} out",
            "tokens_in_est_per_query": sec(t["tokens_in_est"], n, "0.1"),
            "seconds_total": t["seconds"],
            "seconds_per_query": sec(t["seconds"], n, "0.001"),
            "model_steps_per_query": sec(t["steps"], n, "0.1"),
            "api_cost_usd": api_cost_usd(backend)[0],
        },
    }


def _trial_view(log: dict[str, Any], ids: Optional[set[str]] = None) -> dict[str, Any]:
    rs = [r for r in log["rulings"] if ids is None or r["ruling"] in ids]
    steps = [s for r in rs for s in r["steps"]]
    return {
        "rulings": len(rs),
        "outcomes": {
            k: sum(r["outcome"] == k for r in rs)
            for k in ("candidates", "no_candidate", "step_error")
        },
        "steps": len(steps),
        "step_errors": sum(1 for s in steps if s["error"]),
        "step_errors_by_kind": error_kinds(steps),
        "dropped_children": sum(len(s["dropped"]) for s in steps),
        "truncated_children": sum(len(s.get("truncated", [])) for s in steps),
    }


def limits(
    root: Node,
    rows: list[dict[str, Any]],
    nav: dict[str, Any],
    steps: list[dict[str, Any]],
    trial_ids: set[str],
    trial_v1: dict[str, Any],
    trial_v2: dict[str, Any],
) -> dict[str, Any]:
    entries = {r["ruling"]: r for r in nav["rulings"]}
    same = sum(
        1
        for rid in trial_ids
        if entries[rid]["outcome"]
        == next(r for r in trial_v2["rulings"] if r["ruling"] == rid)["outcome"]
        and entries[rid]["candidates"]
        == next(r for r in trial_v2["rulings"] if r["ruling"] == rid)["candidates"]
    )
    root_steps = [(row, entries[row["ruling"]]) for row in rows]
    root_rec = []
    for row, e in root_steps:
        s = next((x for x in e["steps"] if x["parent"] == root.code), None)
        root_rec.append((row, s))
    t = nav["totals"]
    return {
        "r4": {
            "nav_v1_m11_trial": _trial_view(trial_v1),
            "nav_v2_r4_trial": _trial_view(trial_v2),
            "nav_v2_this_run_same_10": _trial_view(nav, trial_ids),
            "same_10_identical_to_r4_trial": f"{same}/{len(trial_ids)}",
        },
        "root_step": {
            "steps": sum(1 for _, s in root_rec if s),
            "without_legal_notes": sum(1 for _, s in root_rec if s and s["notes_omitted"]),
            "errors": sum(1 for _, s in root_rec if s and s["error"]),
            "errors_by_kind": error_kinds([s for _, s in root_rec if s]),
            "dropped_children": sum(len(s["dropped"]) for _, s in root_rec if s),
            "truncated_children": sum(len(s["truncated"]) for _, s in root_rec if s),
            "rulings_with_true_chapter_chosen": sum(
                1
                for row, s in root_rec
                if s and any(c["code"] == row["code"][:2] for c in s["choices"])
            ),
            "rulings_with_no_chapter_chosen": sum(1 for _, s in root_rec if s and not s["choices"]),
            "rulings_with_both_chapters_chosen": sum(
                1 for _, s in root_rec if s and len(s["choices"]) == 2
            ),
        },
        "step_errors": {"total": t["step_errors"], "by_kind": error_kinds(steps)},
        "min_score": {
            "value": nav["constants"]["min_score"],
            "children_dropped": t["dropped_children"],
            "steps_with_drops": sum(1 for s in steps if s["dropped"]),
        },
        "beam_truncation": {
            "children_truncated": t["truncated_children"],
            "steps_with_truncation": sum(1 for s in steps if s["truncated"]),
        },
        "outcomes": nav["outcomes"],
        "steps_over_note_budget": t["notes_omitted_steps"],
        "model_steps": t["steps"],
        "tokens": {
            "in_raw": t["tokens_in"],
            "in_estimate": t["tokens_in_est"],
            "out": t["tokens_out"],
            "in_missing": t["tokens_in_missing"],
            "partial_count_steps": t["tokens_in_partial_steps"],
        },
        "seconds": t["seconds"],
    }


def failures(
    root: Node, rows: list[dict[str, Any]], entries: dict[str, Any], trial_ids: set[str]
) -> dict[str, Any]:
    misses = [
        r
        for r in rows
        if r["ruling"] not in trial_ids
        and not top_k_hit(r["ranked"]["navigator"], r["code"], 3, 10)
    ]
    analysed = {}
    for r in misses:
        e = entries[r["ruling"]]
        path = truth_path(root, r["code"])
        div = first_divergence(path, e["steps"]) if path else {"class": "true code not in tree"}
        analysed[r["ruling"]] = {
            "ruling": r["ruling"],
            "true_code": r["code"],
            "outcome": e["outcome"],
            "navigator_top3": r["ranked"]["navigator"],
            "divergence": div,
        }
    ids = sorted(analysed)
    shown = sorted(random.Random(FAIL_SEED).sample(ids, min(FAIL_SIZE, len(ids))))
    return {
        "seed": FAIL_SEED,
        "held_out_misses": len(ids),
        "classes": dict(
            sorted(Counter(a["divergence"]["class"] for a in analysed.values()).items())
        ),
        "shown": [analysed[i] for i in shown],
    }


# ---------------------------------------------------------------- markdown


def markdown(rep: dict[str, Any]) -> str:
    nav, g, lim = rep["navigator"], rep["gate"], rep["limits"]
    cfg, c = nav["nav_config"], nav["constants"]
    L = [
        "# M11.2 - E2: LLM tree search against keyword, BM25 and vector",
        "",
        f"Rule `{rep['rule']}` (ADR-028): {rep['rulings']} CBP rulings, description only, against the "
        "leaves in force on the ruling date. One run of the frozen navigator; nothing tuned. "
        f"The {rep['held_out']} held-out rulings are the ones outside the 10 M11.1 trial rulings "
        "(their outputs were seen before this run); they are the headline set for the navigator.",
        "",
        "## Accuracy",
        "",
        "| Method | Set | Rulings | Top-1 (10 digits) | Top-3 (10 digits) | Top-1 (6 digits) | Top-3 (6 digits) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for m in METHODS:
        for key in ("all", "held-out", "reachable"):
            x = rep["methods"][m][key]
            L.append(
                f"| {m} | {key} | {x['n']} | {_pct(x['top1_10'])} | {_pct(x['top3_10'])} | "
                f"{_pct(x['top1_6'])} | {_pct(x['top3_6'])} |"
            )
    L += [
        "",
        "Reachable means the ruling's code is a leaf in force on the ruling date. The keyword, BM25 "
        "and vector rows equal `results/m10_baselines.md` (checked by the report). The navigator's "
        "ranked list is its candidates (at most 3), so its top-3 is its whole answer.",
        "",
        f"Navigator: `{nav['nav_version']}`, `{cfg['model']}` (Ollama {cfg['backend_version']}), "
        f"prompt `{c['prompt_version']}` (sha256 `{nav['prompt_sha256'][:12]}`), min_score "
        f"{c['min_score']}, beam {c['beam']}, max candidates {c['max_candidates']}, note budget "
        f"{c['note_char_budget']} characters, num_ctx {cfg.get('num_ctx', 'n/a')}, seed {cfg.get('seed', 'n/a')}. "
        "Model scores are uncalibrated (P50); no confidence is claimed from them.",
        "",
        "## Per heading (all rulings)",
        "",
        "| Heading | Rulings | Method | Top-1 (10) | Top-3 (10) | Top-1 (6) | Top-3 (6) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for h, v in rep["per_heading"].items():
        for m in METHODS:
            x = v[m]
            L.append(
                f"| {h} | {v['n']} | {m} | {_pct(x['top1_10'])} | {_pct(x['top3_10'])} | "
                f"{_pct(x['top1_6'])} | {_pct(x['top3_6'])} |"
            )
    L.append("")
    for h, v in rep["per_heading"].items():
        if v["n"] < SMALL_HEADING:
            L.append(
                f"Heading {h} has only {v['n']} rulings, so its numbers are not meaningful on their own (D24)."
            )
    cl = rep["cost_latency"]
    L += [
        "",
        "## Cost and latency",
        "",
        f"Per query over {cl['queries']} rulings. Local models, no API charge. Keyword and BM25 seconds "
        "were measured in the same run as the navigator; vector latency was not measured in M10.",
        "",
        "| Method | Model tokens per query | Seconds per query | Seconds total | API cost (USD) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for m in METHODS:
        x = cl[m]
        L.append(
            f"| {m} | {x['model_tokens']} | {x['seconds_per_query'] or 'n/a'} | "
            f"{x['seconds_total'] or 'n/a'} | {x['api_cost_usd']} |"
        )
    n = cl["navigator"]
    L += [
        "",
        f"Navigator: {n['model_steps_per_query']} model steps per query; input tokens per query by "
        f"the cautious character estimate: {n['tokens_in_est_per_query']}.",
        "",
        "## Limits",
        "",
        "### R4: nav-v1 against nav-v2 (10 trial rulings, outcomes and step errors)",
        "",
        "| Run | Candidates | No candidate | Step error | Model steps | Step errors | Dropped | Cut by beam | Errors by kind |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for label, key in (
        ("nav-v1 (M11.1 trial)", "nav_v1_m11_trial"),
        ("nav-v2 (R4 trial)", "nav_v2_r4_trial"),
        ("nav-v2 (this run, same 10)", "nav_v2_this_run_same_10"),
    ):
        v = lim["r4"][key]
        o = v["outcomes"]
        L.append(
            f"| {label} | {o['candidates']} | {o['no_candidate']} | {o['step_error']} | {v['steps']} | "
            f"{v['step_errors']} | {v['dropped_children']} | {v['truncated_children']} | "
            f"{json.dumps(v['step_errors_by_kind'])} |"
        )
    L += [
        "",
        f"This run's outputs equal the R4 trial's for {lim['r4']['same_10_identical_to_r4_trial']} of the 10 "
        "(outcome and candidates). The E2 numbers are nav-v2 only; nav-v1 is not an E2 method.",
        "",
        "### Root step (84 or 85)",
        "",
    ]
    r = lim["root_step"]
    L += [
        f"- Root steps: {r['steps']}; sent without legal notes (over the {c['note_char_budget']}-character budget): {r['without_legal_notes']}.",
        f"- Root step errors: {r['errors']} {json.dumps(r['errors_by_kind'])}; children dropped by min_score: {r['dropped_children']}; cut by the beam: {r['truncated_children']}.",
        f"- True chapter among the root choices: {r['rulings_with_true_chapter_chosen']} of {rep['rulings']}; both chapters chosen: {r['rulings_with_both_chapters_chosen']}; none chosen: {r['rulings_with_no_chapter_chosen']}.",
        "",
        "### Step errors, min_score, beam, outcomes, tokens and time",
        "",
    ]
    se, ms, bt, tk = lim["step_errors"], lim["min_score"], lim["beam_truncation"], lim["tokens"]
    o = lim["outcomes"]
    L += [
        f"- Model steps: {lim['model_steps']}; step errors: {se['total']} {json.dumps(se['by_kind'])}.",
        f"- Children dropped by min_score {ms['value']}: {ms['children_dropped']} in {ms['steps_with_drops']} steps.",
        f"- Children cut by the beam (nav-v2 keeps the top {c['beam']}): {bt['children_truncated']} in {bt['steps_with_truncation']} steps.",
        f"- Rulings: {o['candidates']} with candidates, {o['no_candidate']} with no candidate, {o['step_error']} ended by a step error with none.",
        f"- Steps sent without legal notes (over budget): {lim['steps_over_note_budget']}.",
        f"- Tokens in (raw) {tk['in_raw']}, in (estimate) {tk['in_estimate']}, out {tk['out']}; steps with a missing count {tk['in_missing']}, with a partial count {tk['partial_count_steps']}.",
        f"- Seconds (model steps): {lim['seconds']}.",
    ]
    f = rep["failures"]
    L += [
        "",
        "## Failure analysis (held-out rulings the navigator misses in top-3 at 10 digits)",
        "",
        f"{f['held_out_misses']} misses. First step on the true path where the true child was not chosen, "
        f"by class: {json.dumps(f['classes'])}. The {len(f['shown'])} below are drawn with seed {f['seed']} "
        "(model reasons are model text, shown as data).",
        "",
        "| Ruling | True code | Outcome | Navigator top-3 | Step (parent -> true child) | Class | Detail | Notes sent at that step | Chosen instead (code, score, reason) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for a in f["shown"]:
        d = a["divergence"]
        chosen = "; ".join(f"{x[0]} {x[1]}: {x[2]}" for x in d.get("chosen", [])) or "none"
        notes = "n/a" if "notes_omitted" not in d else ("no" if d["notes_omitted"] else "yes")
        L.append(
            f"| {a['ruling']} | {a['true_code']} | {a['outcome']} | {', '.join(a['navigator_top3']) or 'none'} | "
            f"{d.get('parent', '')} -> {d.get('true_child', '')} | {d['class']} | {d.get('detail', '')} | "
            f"{notes} | {chosen.replace('|', '/')} |"
        )
    e1 = g["e1"]
    best = g["best_baseline"]
    L += [
        "",
        "## Gate 2",
        "",
        "Gate text (docs/plan.md): each AI component beats its baseline or is dropped, and the numbers are in `results/`.",
        "",
        "**Facts**",
        "",
        f"- E1 (M08.2): {e1['candidate']} {e1['candidate_norm_accuracy']} normalised accuracy (F1 {e1['candidate_f1']}) against {e1['baseline']} {e1['baseline_norm_accuracy']} (F1 {e1['baseline_f1']}): {e1['decision']}.",
        f"- Best baseline by top-3 at 10 digits over all rulings: {best}.",
    ]
    for key, s in g["sets"].items():
        L.append(
            f"- {key}: navigator top-3 (10 digits) {s['navigator_top3_10']} against {best} {s['best_baseline_top3_10']}; "
            f"both right {s['both']}, only navigator {s['only_navigator']}, only {best} {s['only_baseline']}, neither {s['neither']}."
        )
    L += [
        "",
        "**Assumptions**",
        "",
        "- One run with a fixed seed: run-to-run variance is not measured. Rulings are few (83, and 73 held out), so small differences are not claims.",
        "- Model scores are uncalibrated; min_score 0.5 was fixed before any run and is not tuned.",
        "",
        "**Recommendation (rule fixed in ADR-028)**",
        "",
        f"- E2 decision: the navigator is {g['navigator']} (kept only if strictly higher top-3 at 10 digits on both sets). "
        f"Classifier for later steps: {g['classifier_for_later_steps']}. Its code and tests stay either way.",
        "",
        "Public rulings and the public HTS only; the numbers say how these methods do on this set, not how a broker would.",
        "",
    ]
    return "\n".join(L)


def write_report(rep: dict[str, Any], out: Path) -> tuple[Path, Path]:
    j, md = out / f"{RESULTS_STEM}.json", out / f"{RESULTS_STEM}.md"
    navrun._write(j, json.dumps(rep, indent=1, sort_keys=True) + "\n")
    navrun._write(md, markdown(rep))
    return j, md


# ---------------------------------------------------------------- command line


def _read(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: Optional[list[str]] = None, backend: Optional[NavBackend] = None) -> int:
    ap = argparse.ArgumentParser(description="E2: navigator against the baselines (M11.2)")
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("run", "check", "report"):
        p = sub.add_parser(name)
        p.add_argument("--tree", default="data/tariff_tree_subset.json")
        p.add_argument("--rulings", default="data/rulings/cbp_v1.jsonl")
        if name == "run":
            p.add_argument("--out", default=NAV_LOG)
        else:
            p.add_argument("--nav", default=NAV_LOG)
        if name == "report":
            p.add_argument("--m10", default="results/m10_baselines.json")
            p.add_argument("--e1", default="results/m08_e1.json")
            p.add_argument("--trial-v1", default="results/m11_nav_trial.json")
            p.add_argument("--trial-v2", default="results/r4_nav_trial.json")
            p.add_argument("--out", default="results")
    args = ap.parse_args(argv)
    try:
        records, errors = load(Path(args.rulings))
    except Exception as e:  # missing file
        print(f"error: {e}")
        return 2
    if errors:
        print("\n".join(f"error: {e}" for e in errors[:10]))
        return 2
    if args.command == "run":
        out = Path(args.out)
        if out.exists():
            print(f"error: {out} exists; E2 runs once (use a new --out)")
            return 2
        try:
            backend = backend or get_nav_backend(os.environ)
            log = run(backend, load_tree(args.tree), load_legal_notes(args.tree), records)
        except SettingsError as e:
            print(f"error: {e}")
            return 2
        except (BackendUnavailable, BackendError) as e:
            print(f"error: backend: {e}")
            print("nothing was written; no step was retried")
            return 3
        except PinMismatch as e:
            print(f"error: pinned configuration differs: {e}")
            print("nothing was written")
            return 1
        navrun._write(out, navrun.dumps(log))
        print(navrun.summary(log))
        print(f"wrote {out}")
        return 0
    try:
        nav = _read(args.nav)
    except (OSError, ValueError) as e:
        print(f"error: {e}")
        return 2
    problems = check_log(nav, records)
    for p in problems:
        print(f"FAIL: {p}")
    if args.command == "check":
        print("gate: " + ("MET" if not problems else "NOT MET"))
        return 1 if problems else 0
    if problems:
        return 1
    try:
        m10, e1 = _read(args.m10), _read(args.e1)
        v1, v2 = _read(args.trial_v1), _read(args.trial_v2)
        tree = load_tree(args.tree)
        engine = sa.create_engine(DbSettings.from_env().sqlalchemy_url)
    except (OSError, ValueError) as e:
        print(f"error: {e}")
        return 2
    except SettingsError as e:
        print(f"error: {e}")
        return 2
    try:
        with engine.connect() as conn:
            vec = stored_vector_rankings(conn, tree, records, m10["vector_model"]["model_digest"])
        rep = build_report(tree, records, nav, m10, e1, v1, v2, vec)
    except ReportError as e:
        print(f"error: {e}")
        return 1
    finally:
        engine.dispose()
    j, md = write_report(rep, Path(args.out))
    g = rep["gate"]
    for m in METHODS:
        for key in ("all", "held-out"):
            x = rep["methods"][m][key]
            print(
                f"{m:<9} {key:<8} n={x['n']:<3} top1 {x['top1_10']['ratio'] or 'n/a'} top3 "
                f"{x['top3_10']['ratio'] or 'n/a'} (10 digits)  top1 {x['top1_6']['ratio'] or 'n/a'} "
                f"top3 {x['top3_6']['ratio'] or 'n/a'} (6 digits)"
            )
    print(
        f"navigator {g['navigator']}; classifier for later steps: {g['classifier_for_later_steps']}"
    )
    print(f"wrote {j} and {md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
