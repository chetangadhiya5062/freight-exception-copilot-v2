"""Experiment E1: document VLM vs OCR plus rules on field extraction (M08.2, ADR-018).

    uv run python -m freight_exceptions.e1 sweep --runs data/extracted/e1-sweep \\
        --rendered data/rendered/v1 --tune-backend <name> --out results
    uv run python -m freight_exceptions.e1 preflight --sweep results/m08_e1_size_sweep.json \\
        --max-side <n>
    uv run python -m freight_exceptions.e1 report --baseline <run> --candidate <run> \\
        --sweep results/m08_e1_size_sweep.json --rendered data/rendered/v1 --out results

Scoring side only: reads extraction page records and the rendered boxes.json, whose values
are what is printed on the page. ground_truth.json is never opened (its fields hold the
values before injected errors and negative controls, ADR-017). Backend names come from the
command line, never from this module (CLAUDE.md rule 15).

`sweep` scores dev runs (bundles 1-100 only) at several image sizes and picks one size by a
rule fixed in advance. `report` scores the test split and refuses unless both runs cover
every page of bundles 101-200 with one model digest and prompt, the baseline ran at full
size and the candidate at the size the sweep chose. Ratios are Decimal strings; the results
have no timestamps."""

from __future__ import annotations

import argparse
import json
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from statistics import median
from typing import Any, Optional

from .bbox_calibrate import HIT_IOU, iou
from .extract import (
    DEV_MAX_BUNDLE,
    FIELDS,
    MONEY_FIELDS,
    TEST_MAX_BUNDLE,
    doc_type_of,
)
from .modelio import api_cost_usd
from .score import ratio

STEP = "M08.2"
SWEEP_STEM = "m08_e1_size_sweep"
RESULTS_STEM = "m08_e1"
TEST_BUNDLES = list(range(DEV_MAX_BUNDLE + 1, TEST_MAX_BUNDLE + 1))
Q = Decimal("0.001")

# Size rule, fixed before the test run: the smallest size within these margins of full size.
ACC_SLACK = Decimal("0.010")
HIT_SLACK = Decimal("0.020")
THRESHOLDS = ("0.5", "0.8", "0.9", "0.95")

NO_SPACE_UPPER = ("bl_number", "container_no")
NO_SPACE = ("hts_code",)
NUMBERS = ("gross_weight_kg", "net_weight_kg", "quantity")
NORMALISATION = {
    "all fields": "strip; runs of whitespace become one space",
    "bl_number, container_no": "remove spaces; upper case",
    "hts_code": "remove spaces",
    "gross_weight_kg, net_weight_kg, quantity": "remove spaces and commas",
    "total_value_usd": "remove $, US$, USD, commas and spaces; compare as a decimal number",
    "consignee, port_of_discharge, country_of_origin, discharged_on": "case kept",
}


class E1Error(Exception):
    pass


def _q(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value.quantize(Q, ROUND_HALF_UP))


def _s(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value)


def parse_money_e1_legacy(text: str) -> Decimal:
    # FROZEN for the M08 E1 results (ADR-029): do not use, change or "fix"; use settlement.parse_money.
    cleaned = re.sub(r"(?i)\bUSD\b|US\$|\$|,|\s", "", text)
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"not a money amount: {text!r}") from None
    if not value.is_finite():
        raise ValueError(f"not a money amount: {text!r}")
    return value


def normalise(field: str, value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = " ".join(value.split())
    if field in NO_SPACE_UPPER:
        return text.replace(" ", "").upper()
    if field in NO_SPACE:
        return text.replace(" ", "")
    if field in NUMBERS:
        return re.sub(r"[\s,]", "", text)
    if field in MONEY_FIELDS:
        try:
            return format(parse_money_e1_legacy(text).normalize(), "f")
        except ValueError:
            return text
    return text


# ---------------------------------------------------------------- rows


def run_info(run: Path) -> dict[str, Any]:
    path = run / "run_config.json"
    if not path.exists():
        raise E1Error(f"no run_config.json in {run}")
    return json.loads(path.read_text())


def field_rows(run: Path, rendered: Path, bundles: list[int]) -> tuple[list, list, list]:
    """(field rows, page records, missing pages) for the given bundles."""
    rows, pages, missing = [], [], []
    for n in bundles:
        folder = rendered / f"bundle_{n:04d}"
        boxes = json.loads((folder / "boxes.json").read_text())
        pngs = sorted(folder.glob("*.png"))
        if not pngs:
            raise E1Error(f"no pages in {folder}")
        for png in pngs:
            doc_type = doc_type_of(png)
            page_file = run / folder.name / f"{png.stem}.json"
            if not page_file.exists():
                missing.append(f"{folder.name}/{png.name}")
                continue
            page = json.loads(page_file.read_text())
            pages.append(page)
            doc = boxes["documents"][doc_type]
            for name in FIELDS[doc_type]:
                gold = doc["fields"].get(name)
                if gold is None:
                    raise E1Error(f"{folder.name} {doc_type}: no printed {name} in boxes.json")
                item = page["fields"].get(name, {}) if page.get("valid") else {}
                value = item.get("value")
                box = item.get("bbox")
                rows.append(
                    {
                        "bundle": n,
                        "doc_type": doc_type,
                        "field": name,
                        "layout": boxes["layout"],
                        "noise": doc["noise"]["level"],
                        "value": value,
                        "confidence": Decimal(item.get("confidence", "0")),
                        "raw_ok": value is not None and value == gold["value"],
                        "norm_ok": value is not None
                        and normalise(name, value) == normalise(name, gold["value"]),
                        "iou": None if box is None else iou(box, gold["bbox"]),
                    }
                )
    return rows, pages, missing


# ---------------------------------------------------------------- metrics


def cell(rows: list[dict]) -> dict[str, Any]:
    n = len(rows)
    raw = sum(r["raw_ok"] for r in rows)
    norm = sum(r["norm_ok"] for r in rows)
    ious = [r["iou"] for r in rows if r["iou"] is not None]
    hits = sum(i >= HIT_IOU for i in ious)
    return {
        "fields": n,
        "raw_correct": raw,
        "raw_accuracy": _s(ratio(raw, n)),
        "norm_correct": norm,
        "norm_accuracy": _s(ratio(norm, n)),
        "with_box": len(ious),
        "box_hits": hits,
        "box_hit_rate": _s(ratio(hits, n)),
        "median_iou": _q(median(ious)) if ious else None,
    }


def by(rows: list[dict], key: str) -> dict[str, Any]:
    return {k: cell([r for r in rows if r[key] == k]) for k in sorted({r[key] for r in rows})}


def f1(rows: list[dict]) -> dict[str, Any]:
    """Normalised exact match: TP = correct, predicted = non-null values, gold = all fields."""
    tp = sum(r["norm_ok"] for r in rows)
    predicted = sum(r["value"] is not None for r in rows)
    return {
        "tp": tp,
        "predicted": predicted,
        "gold": len(rows),
        "precision": _s(ratio(tp, predicted)),
        "recall": _s(ratio(tp, len(rows))),
        "f1": _s(ratio(2 * tp, predicted + len(rows))),
    }


def routing(rows: list[dict]) -> list[dict[str, Any]]:
    """Fields under the threshold (or without a value) go to review; the rest are accepted."""
    out = []
    for t in THRESHOLDS:
        auto = [r for r in rows if r["value"] is not None and r["confidence"] >= Decimal(t)]
        review = len(rows) - len(auto)
        correct = sum(r["norm_ok"] for r in auto)
        out.append(
            {
                "threshold": t,
                "review": review,
                "review_share": _s(ratio(review, len(rows))),
                "accepted": len(auto),
                "accepted_correct": correct,
                "accepted_accuracy": _s(ratio(correct, len(auto))),
            }
        )
    return out


def error_kind(text: str) -> str:
    if text.startswith("schema:"):
        return "schema"
    if "timed out" in text:
        return "timeout"
    if text.startswith("output cut"):
        return "output_cut"
    return "other"


def page_stats(pages: list[dict]) -> dict[str, Any]:
    seconds = [Decimal(p["seconds"]) for p in pages]
    kinds: dict[str, int] = {}
    for p in pages:
        if not p.get("valid"):
            kind = error_kind(p.get("error") or "")
            kinds[kind] = kinds.get(kind, 0) + 1
    return {
        "pages": len(pages),
        "pages_valid": sum(bool(p.get("valid")) for p in pages),
        "pages_error": sum(not p.get("valid") for p in pages),
        "page_errors_by_kind": kinds,
        "fields_invalid": sum("invalid" in f for p in pages for f in p["fields"].values()),
        "thinking_leaked": sum(bool(p.get("thinking_leaked")) for p in pages),
        "seconds_total": str(sum(seconds, Decimal(0))),
        "seconds_per_page_mean": _q(sum(seconds, Decimal(0)) / len(seconds)) if seconds else None,
        "seconds_per_page_median": _q(median(seconds)) if seconds else None,
        "seconds_per_page_max": str(max(seconds)) if seconds else None,
    }


def one_value(pages: list[dict], key: str, run: Path) -> Any:
    values = {json.dumps(p.get(key)) for p in pages}
    if not pages and key == "bbox_mode":
        return None  # a run of error pages only has no box mode
    if len(values) != 1:
        raise E1Error(f"{run}: pages differ in {key}: {sorted(values)}")
    return pages[0].get(key)


def backend_result(run: Path, rendered: Path, bundles: list[int]) -> tuple[dict, list, list]:
    """(metrics, field rows, page records) of one complete run."""
    rows, pages, missing = field_rows(run, rendered, bundles)
    if missing:
        raise E1Error(
            f"{run}: {len(missing)} of {len(missing) + len(pages)} pages missing "
            f"(first: {missing[0]}); finish the run first"
        )
    info = run_info(run)
    # One image size and one box mode over the whole run (B19); error pages carry no bbox_mode.
    max_side = one_value(pages, "max_side", run)
    if max_side != info["max_side"]:
        raise E1Error(f"{run}: pages have max_side {max_side}, run_config has {info['max_side']}")
    one_value(pages, "image_size_sent", run)
    one_value([p for p in pages if p.get("valid")], "bbox_mode", run)
    backend = one_value(pages, "backend", run)
    cost, cost_basis = api_cost_usd(backend)
    result = {
        "run": str(run),
        "backend": backend,
        "model": one_value(pages, "model", run),
        "model_digest": one_value(pages, "model_digest", run),
        "prompt_version": one_value(pages, "prompt_version", run),
        "prompt_sha256": one_value(pages, "prompt_sha256", run),
        "max_side": info["max_side"],
        "bbox_mode": info["bbox_mode"],
        "overall": cell(rows),
        "f1_normalised": f1(rows),
        "by_field": by(rows, "field"),
        "by_doc_type": by(rows, "doc_type"),
        "by_layout": by(rows, "layout"),
        "by_noise": by(rows, "noise"),
        "routing": routing(rows),
        "pages": page_stats(pages),
        "api_cost_usd": cost,
        "api_cost_basis": cost_basis,
    }
    return result, rows, pages


def _dump(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")


def _bundles_of(run: Path) -> list[int]:
    summary = run / "run.json"
    if not summary.exists():
        raise E1Error(f"no run.json in {run}; the run has not finished")
    return json.loads(summary.read_text())["bundles"]


# ---------------------------------------------------------------- sweep


def choose_size(runs: list[dict[str, Any]]) -> int:
    """Smallest max side within ACC_SLACK and HIT_SLACK of full size, with no more page
    errors; full size (0) when no smaller size qualifies."""
    full = [r for r in runs if r["max_side"] == 0]
    if len(full) != 1:
        raise E1Error("the sweep needs exactly one full-size run (max side 0)")
    f = full[0]

    def ok(r: dict) -> bool:
        a, h = r["norm_accuracy"], r["box_hit_rate"]
        return (
            a is not None
            and h is not None
            and Decimal(a) >= Decimal(f["norm_accuracy"]) - ACC_SLACK
            and Decimal(h) >= Decimal(f["box_hit_rate"]) - HIT_SLACK
            and r["pages_error"] <= f["pages_error"]
        )

    smaller = [r for r in runs if r["max_side"] != 0 and ok(r)]
    return min(r["max_side"] for r in smaller) if smaller else 0


def sweep(runs_dir: Path, rendered: Path, tune_backend: str) -> dict[str, Any]:
    runs = sorted(p.parent for p in runs_dir.glob("*/run_config.json"))
    if not runs:
        raise E1Error(f"no runs in {runs_dir}")
    bundle_sets = set()
    rows_out = []
    for run in runs:
        info = run_info(run)
        bundles = _bundles_of(run)
        if max(bundles) > DEV_MAX_BUNDLE or info.get("split") != "dev":
            raise E1Error(f"{run}: the sweep uses dev bundles 1-{DEV_MAX_BUNDLE} only")
        bundle_sets.add(tuple(bundles))
        result, _, pages = backend_result(run, rendered, bundles)
        rows_out.append(
            {
                "run": run.name,
                "backend": result["backend"],
                "model": result["model"],
                "max_side": result["max_side"],
                "image_size_sent": one_value(pages, "image_size_sent", run),
                "pages": result["pages"]["pages"],
                "pages_error": result["pages"]["pages_error"],
                "fields": result["overall"]["fields"],
                "raw_accuracy": result["overall"]["raw_accuracy"],
                "norm_accuracy": result["overall"]["norm_accuracy"],
                "box_hit_rate": result["overall"]["box_hit_rate"],
                "median_iou": result["overall"]["median_iou"],
                "seconds_per_page_mean": result["pages"]["seconds_per_page_mean"],
                "seconds_per_page_median": result["pages"]["seconds_per_page_median"],
            }
        )
    if len(bundle_sets) != 1:
        raise E1Error("sweep runs cover different bundles")
    tuned = [r for r in rows_out if r["backend"] == tune_backend]
    if not tuned:
        raise E1Error(f"no runs of backend {tune_backend!r} in {runs_dir}")
    rows_out.sort(
        key=lambda r: (
            r["backend"] != tune_backend,
            r["backend"],
            r["max_side"] != 0,
            -r["max_side"],
        )
    )
    return {
        "step": STEP,
        "purpose": "dev-only tuning of the image size; not a reported result",
        "bundles": list(bundle_sets.pop()),
        "tuned_backend": tune_backend,
        "rule": {
            "acc_slack": str(ACC_SLACK),
            "hit_slack": str(HIT_SLACK),
            "text": "smallest max side whose normalised accuracy >= full - acc_slack, box hit "
            "rate >= full - hit_slack and page errors <= full; else full size (0)",
        },
        "runs": rows_out,
        "chosen_max_side": choose_size(tuned),
    }


def sweep_markdown(s: dict[str, Any]) -> str:
    lines = [
        "# M08.2 E1 image-size sweep (dev bundles only)",
        "",
        f"Purpose: {s['purpose']}. Bundles {', '.join(map(str, s['bundles']))} "
        f"(first two of each layout after the M08.1 trial).",
        "Scored against the printed values and boxes in boxes.json. Max side 0 = full size.",
        "",
        "| Run | Backend | Max side | Sent size | Pages | Page errors | Fields | Raw acc. "
        "| Norm. acc. | Box hit rate | Median IoU | s/page mean | s/page median |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in s["runs"]:
        size = "x".join(map(str, r["image_size_sent"]))
        lines.append(
            f"| {r['run']} | {r['backend']} | {r['max_side']} | {size} | {r['pages']} "
            f"| {r['pages_error']} | {r['fields']} | {r['raw_accuracy']} | {r['norm_accuracy']} "
            f"| {r['box_hit_rate']} | {r['median_iou']} | {r['seconds_per_page_mean']} "
            f"| {r['seconds_per_page_median']} |"
        )
    lines += [
        "",
        f"Rule (fixed before the test run): {s['rule']['text']}; acc_slack "
        f"{s['rule']['acc_slack']}, hit_slack {s['rule']['hit_slack']}.",
        "",
        f"**Chosen max side for `{s['tuned_backend']}`: {s['chosen_max_side']}**",
        "",
    ]
    return "\n".join(lines)


def preflight(sweep_file: Path, max_side: str) -> int:
    if not sweep_file.exists():
        raise E1Error(f"{sweep_file} is missing; run make e1-sweep first")
    chosen = json.loads(sweep_file.read_text())["chosen_max_side"]
    if max_side != str(chosen):
        raise E1Error(f"max side {max_side} is not the size the sweep chose ({chosen})")
    return chosen


# ---------------------------------------------------------------- report


def points(a: Optional[str], b: Optional[str]) -> Optional[str]:
    if a is None or b is None:
        return None
    return str(((Decimal(b) - Decimal(a)) * 100).quantize(Decimal("0.1"), ROUND_HALF_UP))


def paired(base: list[dict], cand: list[dict]) -> dict[str, int]:
    key = lambda r: (r["bundle"], r["doc_type"], r["field"])  # noqa: E731
    b = {key(r): r["norm_ok"] for r in base}
    c = {key(r): r["norm_ok"] for r in cand}
    if b.keys() != c.keys():
        raise E1Error("baseline and candidate cover different fields")
    return {
        "both_right": sum(b[k] and c[k] for k in b),
        "only_candidate_right": sum(c[k] and not b[k] for k in b),
        "only_baseline_right": sum(b[k] and not c[k] for k in b),
        "both_wrong": sum(not b[k] and not c[k] for k in b),
    }


def tuned_digest(sweep_file: Path, sweep_runs: Path, backend: str) -> str:
    """Model digest of the sweep run that chose the size; the candidate must be that model."""
    sweep_data = json.loads(sweep_file.read_text())
    if backend != sweep_data["tuned_backend"]:
        raise E1Error(
            f"the candidate backend {backend!r} is not the one the sweep tuned "
            f"({sweep_data['tuned_backend']!r})"
        )
    rows = [
        r
        for r in sweep_data["runs"]
        if r["backend"] == backend and r["max_side"] == sweep_data["chosen_max_side"]
    ]
    if len(rows) != 1:
        raise E1Error(f"{sweep_file} has {len(rows)} tuned runs; expected exactly one")
    run = sweep_runs / rows[0]["run"]
    digests = {json.loads(p.read_text()).get("model_digest") for p in run.glob("bundle_*/*.json")}
    if len(digests) != 1:
        raise E1Error(f"{run}: the tuned sweep run needs exactly one model digest, found {digests}")
    return digests.pop()


def report(
    baseline: Path, candidate: Path, sweep_file: Path, rendered: Path, sweep_runs: Path
) -> dict[str, Any]:
    for run in (baseline, candidate):
        if run_info(run).get("split") != "test" or _bundles_of(run) != TEST_BUNDLES:
            raise E1Error(
                f"{run}: the report needs a test-split run of bundles "
                f"{TEST_BUNDLES[0]}-{TEST_BUNDLES[-1]}"
            )
    if run_info(baseline)["max_side"] != 0:
        raise E1Error("the baseline is not tuned; it must run at full size (max side 0)")
    chosen = preflight(sweep_file, str(run_info(candidate)["max_side"]))
    base, base_rows, _ = backend_result(baseline, rendered, TEST_BUNDLES)
    cand, cand_rows, _ = backend_result(candidate, rendered, TEST_BUNDLES)
    if base["prompt_sha256"] != cand["prompt_sha256"]:
        raise E1Error("baseline and candidate used different prompts")
    tuned = tuned_digest(sweep_file, sweep_runs, cand["backend"])
    if cand["model_digest"] != tuned:
        raise E1Error(
            f"the candidate model digest {cand['model_digest'][:12]} differs from the sweep's "
            f"tuned run {tuned[:12]}; the size was not tuned on this model"
        )
    return {
        "step": STEP,
        "experiment": "E1",
        "question": "Does a document VLM beat OCR plus rules on field extraction?",
        "split": {
            "bundles": f"{TEST_BUNDLES[0]}-{TEST_BUNDLES[-1]}",
            "pages": cand["pages"]["pages"],
            "fields": cand["overall"]["fields"],
        },
        "scoring": {
            "truth": "printed values and boxes in boxes.json (never ground_truth.json)",
            "hit_iou": str(HIT_IOU),
            "box_hit_rate": "IoU >= hit_iou over all fields; a missing box is a miss",
            "median_iou": "over fields with a returned box",
            "error_pages": "every field on a page that failed validation counts as wrong",
            "normalisation": NORMALISATION,
        },
        "size": {"candidate_max_side": chosen, "sweep": str(sweep_file)},
        "baseline": base,
        "candidate": cand,
        "comparison": {
            "raw_accuracy_points": points(
                base["overall"]["raw_accuracy"], cand["overall"]["raw_accuracy"]
            ),
            "norm_accuracy_points": points(
                base["overall"]["norm_accuracy"], cand["overall"]["norm_accuracy"]
            ),
            "f1_points": points(base["f1_normalised"]["f1"], cand["f1_normalised"]["f1"]),
            "box_hit_rate_points": points(
                base["overall"]["box_hit_rate"], cand["overall"]["box_hit_rate"]
            ),
            "paired_fields_normalised": paired(base_rows, cand_rows),
        },
    }


def _table(title: str, key: str, r: dict[str, Any]) -> list[str]:
    b, c = r["baseline"][key], r["candidate"][key]
    lines = [
        f"### {title}",
        "",
        "| Group | Fields | Baseline raw | Baseline norm. | Baseline box hit "
        "| Candidate raw | Candidate norm. | Candidate box hit |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for g in sorted(set(b) | set(c)):
        x, y = b[g], c[g]
        lines.append(
            f"| {g} | {x['fields']} | {x['raw_accuracy']} | {x['norm_accuracy']} "
            f"| {x['box_hit_rate']} | {y['raw_accuracy']} | {y['norm_accuracy']} "
            f"| {y['box_hit_rate']} |"
        )
    return lines + [""]


def report_markdown(r: dict[str, Any]) -> str:
    b, c, cmp = r["baseline"], r["candidate"], r["comparison"]

    def name(x: dict) -> str:
        return f"`{x['backend']}` `{x['model']}` (max side {x['max_side']})"

    rows = [
        ("Raw exact-match accuracy", "overall", "raw_accuracy"),
        ("Normalised exact-match accuracy", "overall", "norm_accuracy"),
        ("Normalised F1", "f1_normalised", "f1"),
        ("Normalised precision", "f1_normalised", "precision"),
        ("Normalised recall", "f1_normalised", "recall"),
        ("Box hit rate (IoU >= 0.5)", "overall", "box_hit_rate"),
        ("Median IoU", "overall", "median_iou"),
        ("Fields with a box", "overall", "with_box"),
        ("Seconds per page, mean", "pages", "seconds_per_page_mean"),
        ("Seconds per page, median", "pages", "seconds_per_page_median"),
        ("Seconds per page, max", "pages", "seconds_per_page_max"),
        ("Seconds total", "pages", "seconds_total"),
        ("Pages failing validation", "pages", "pages_error"),
        ("Fields marked invalid", "pages", "fields_invalid"),
    ]
    p = cmp["paired_fields_normalised"]
    lines = [
        "# M08.2 E1 - document VLM vs OCR plus rules",
        "",
        "## Facts",
        "",
        f"Test split: bundles {r['split']['bundles']}, {r['split']['pages']} pages, "
        f"{r['split']['fields']} fields. Scored against {r['scoring']['truth']}.",
        f"Baseline: {name(b)}. Candidate: {name(c)}, size chosen on dev bundles "
        f"({r['size']['sweep']}). Prompt `{c['prompt_version']}` sha `{c['prompt_sha256'][:12]}`; "
        f"candidate digest `{c['model_digest'][:12]}`.",
        "",
        "| Metric | Baseline | Candidate |",
        "| --- | --- | --- |",
    ]
    for label, group, key in rows:
        lines.append(f"| {label} | {b[group][key]} | {c[group][key]} |")
    lines += [
        f"| Page errors by kind | {b['pages']['page_errors_by_kind'] or '-'} "
        f"| {c['pages']['page_errors_by_kind'] or '-'} |",
        f"| API cost (USD) | {b['api_cost_usd']} | {c['api_cost_usd']} |",
        "",
        f"Candidate minus baseline: normalised accuracy {cmp['norm_accuracy_points']} points, "
        f"raw accuracy {cmp['raw_accuracy_points']} points, F1 {cmp['f1_points']} points, "
        f"box hit rate {cmp['box_hit_rate_points']} points.",
        f"Paired fields (normalised): both right {p['both_right']}, only candidate right "
        f"{p['only_candidate_right']}, only baseline right {p['only_baseline_right']}, "
        f"both wrong {p['both_wrong']}.",
        "",
    ]
    lines += _table("By field", "by_field", r)
    lines += _table("By document type", "by_doc_type", r)
    lines += _table("By layout", "by_layout", r)
    lines += _table("By noise level", "by_noise", r)
    lines += [
        "### Review routing (field goes to review when its confidence is under the threshold)",
        "",
        "| Threshold | Baseline to review | Baseline accepted accuracy "
        "| Candidate to review | Candidate accepted accuracy |",
        "| --- | --- | --- | --- | --- |",
    ]
    for x, y in zip(b["routing"], c["routing"], strict=True):
        lines.append(
            f"| {x['threshold']} | {x['review_share']} | {x['accepted_accuracy']} "
            f"| {y['review_share']} | {y['accepted_accuracy']} |"
        )
    lines += [
        "",
        "## Scoring definitions",
        "",
        f"- Box hit rate: {r['scoring']['box_hit_rate']}; median IoU: {r['scoring']['median_iou']}.",
        f"- Error pages: {r['scoring']['error_pages']}.",
    ]
    lines += [f"- Normalisation, {k}: {v}." for k, v in r["scoring"]["normalisation"].items()]
    lines += [
        "",
        "## Assumptions and limits",
        "",
        "- Pages are synthetic renders (3 layouts, seeded noise); real scans will score lower.",
        "- Seconds are wall time on the machine that ran the extraction, model loaded. API cost: "
        f"baseline {b['api_cost_usd']} ({b['api_cost_basis']}); "
        f"candidate {c['api_cost_usd']} ({c['api_cost_basis']}).",
        "- The design target (+10 F1 points on real pages) cannot be judged on synthetic pages.",
        "- Confidence values are self-reported by each backend and are not calibrated.",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="E1: score extraction runs")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sw = sub.add_parser("sweep")
    sw.add_argument("--runs", required=True)
    sw.add_argument("--rendered", default="data/rendered/v1")
    sw.add_argument("--tune-backend", required=True)
    sw.add_argument("--out", default="results")
    pf = sub.add_parser("preflight")
    pf.add_argument("--sweep", required=True)
    pf.add_argument("--max-side", required=True)
    rp = sub.add_parser("report")
    rp.add_argument("--baseline", required=True)
    rp.add_argument("--candidate", required=True)
    rp.add_argument("--sweep", required=True)
    rp.add_argument("--sweep-runs", required=True, help="folder holding the sweep's run folders")
    rp.add_argument("--rendered", default="data/rendered/v1")
    rp.add_argument("--out", default="results")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "sweep":
            result = sweep(Path(args.runs), Path(args.rendered), args.tune_backend)
            out = Path(args.out)
            _dump(out / f"{SWEEP_STEM}.json", result)
            md = sweep_markdown(result)
            (out / f"{SWEEP_STEM}.md").write_text(md)
        elif args.cmd == "preflight":
            chosen = preflight(Path(args.sweep), args.max_side)
            print(f"ok: max side {chosen} matches {args.sweep}")
            return 0
        else:
            result = report(
                Path(args.baseline),
                Path(args.candidate),
                Path(args.sweep),
                Path(args.rendered),
                Path(args.sweep_runs),
            )
            out = Path(args.out)
            _dump(out / f"{RESULTS_STEM}.json", result)
            md = report_markdown(result)
            (out / f"{RESULTS_STEM}.md").write_text(md)
    except E1Error as e:
        print(f"error: {e}")
        return 2
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
