"""Reconciliation scoring against the synthetic ground truth (M06.2).

    uv run python -m freight_exceptions.score --data data/synthetic/v1 --out results

Runs the read-only investigation on every bundle, turns its findings, D&D invoice defects
and WAITING_DOCS state into labels, and compares them with ground_truth.json. Writes
precision and recall per injected error type, false alarms on negative controls, and the
per-bundle labels to results/. Ratios are Decimal strings (3 places, half up); no floats,
no timestamps, so the same data gives byte-identical results."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Optional

from .rates import RateTable
from .synth import ERROR_TYPES, NEGATIVE_CONTROLS, manifest_hash
from .workflow import Case, State, investigate, load_scenario

STEP = "M06.2"
RESULTS_STEM = "m06_reconciliation"
DD_DEFECT_LABELS = {
    "Missing required content": "MISSING_CONTENT",
    "Issued ": "LATE_ISSUE",
    "Invoice applies ": "FREE_TIME_MISMATCH",
    "Billed USD ": "AMOUNT_MISMATCH",
    "Charges start on ": "CHARGE_START_IN_FREE_TIME",
    "Invoice dated ": "INVOICE_DATE_BEFORE_CHARGE",
}


def ratio(num: int, den: int) -> Optional[Decimal]:
    if den == 0:
        return None
    return (Decimal(num) / Decimal(den)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _s(d: Optional[Decimal]) -> Optional[str]:
    return None if d is None else str(d)


def dd_labels(defects: list[str]) -> set[str]:
    out = set()
    for text in defects:
        label = next((v for k, v in DD_DEFECT_LABELS.items() if text.startswith(k)), None)
        if label is None:
            raise ValueError(f"no label for D&D defect: {text!r}")
        out.add(label)
    return out


def expected_labels(truth: dict) -> set[str]:
    labels = set(truth["expected_findings"]) | set(truth["expected_dd_defects"])
    if truth["expected_state"] == State.WAITING_DOCS.value:
        labels.add(State.WAITING_DOCS.value)
    return labels


def _predict(folder: Path, rates: RateTable, tree: Path) -> tuple[set[str], list[bool]]:
    sc = load_scenario(folder)
    case = Case(folder.name, sc["shipment"]["container_no"], "CUSTOMS_HOLD")
    investigate(case, sc, rates, tree, date.fromisoformat(sc["shipment"]["as_of"]))
    labels = {f.rule_id for f in case.findings if f.severity != "info"}
    if case.state == State.WAITING_DOCS:
        labels.add(State.WAITING_DOCS.value)
    elif case.state == State.ESCALATED:
        raise RuntimeError(f"{folder.name} escalated: {case.context.get('rate_error')}")
    if "dd_check" in case.context:
        labels |= dd_labels(case.context["dd_check"].defects)
    hints = [f.hypothesis is not None for f in case.findings if f.rule_id == "WEIGHT_VARIANCE"]
    return labels, hints


def metrics(rows: list[dict]) -> dict[str, Any]:
    per: dict[str, Any] = {}
    for err, label in ERROR_TYPES.items():
        tp = sum(1 for r in rows if r["error"] == err and label in r["predicted"])
        fn = sum(1 for r in rows if r["error"] == err and label not in r["predicted"])
        fp = sum(1 for r in rows if label in r["predicted"] and label not in r["expected"])
        per[err] = {
            "label": label,
            "bundles": sum(1 for r in rows if r["error"] == err),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": _s(ratio(tp, tp + fp)),
            "recall": _s(ratio(tp, tp + fn)),
        }
    tp = fp = fn = 0
    unexpected: Counter[str] = Counter()
    for r in rows:
        exp, pred = set(r["expected"]), set(r["predicted"])
        tp += len(pred & exp)
        fp += len(pred - exp)
        fn += len(exp - pred)
        unexpected.update(pred - exp)
    controls = {
        c: {
            "bundles": sum(1 for r in rows if r["control"] == c),
            "false_alarms": sum(1 for r in rows if r["control"] == c and r["predicted"]),
        }
        for c in NEGATIVE_CONTROLS
    }
    return {
        "per_error_type": per,
        "overall": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": _s(ratio(tp, tp + fp)),
            "recall": _s(ratio(tp, tp + fn)),
            "f1": _s(ratio(2 * tp, 2 * tp + fp + fn)),
        },
        "negative_controls": controls,
        "clean_bundles_with_false_alarm": sum(
            1 for r in rows if r["error"] is None and r["predicted"]
        ),
        "unexpected_labels": dict(sorted(unexpected.items())),
    }


def score_dataset(data: str | Path, rates_path: str | Path, tree: str | Path) -> dict[str, Any]:
    data = Path(data)
    folders = sorted(data.glob("bundle_*"))
    if not folders:
        raise FileNotFoundError(f"no bundles in {data}; run `make data` first")
    rates = RateTable.load(rates_path)
    rows, hints = [], []
    truths = []
    for b in folders:
        truth = json.loads((b / "ground_truth.json").read_text(encoding="utf-8"))
        truths.append(truth)
        predicted, h = _predict(b, rates, Path(tree))
        hints += h
        rows.append(
            {
                "bundle": truth["bundle_id"],
                "error": truth["injected"][0]["type"] if truth["injected"] else None,
                "control": truth["negative_controls"][0]["type"]
                if truth["negative_controls"]
                else None,
                "expected": sorted(expected_labels(truth)),
                "predicted": sorted(predicted),
            }
        )
    m = metrics(rows)
    m["weight_transposition_hint"] = {"findings": len(hints), "with_hint": sum(hints)}
    return {
        "step": STEP,
        "generator_version": truths[0]["generator_version"],
        "seed": truths[0]["seed"],
        "count": len(rows),
        "dataset_hash": manifest_hash(data),
        "system": "workflow.investigate (reconcile + check_invoice + required documents)",
        "metrics": m,
        "bundles": rows,
    }


def _markdown(rep: dict) -> str:
    m = rep["metrics"]
    lines = [
        "# M06.2 Reconciliation scoring",
        "",
        f"Data set `{rep['dataset_hash']}` ({rep['generator_version']}, seed {rep['seed']}, "
        f"{rep['count']} bundles). System: {rep['system']}.",
        "",
        "| Error type | Expected label | Bundles | TP | FP | FN | Precision | Recall |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for err, r in m["per_error_type"].items():
        lines.append(
            f"| {err} | {r['label']} | {r['bundles']} | {r['tp']} | {r['fp']} | {r['fn']} "
            f"| {r['precision'] or 'n/a'} | {r['recall'] or 'n/a'} |"
        )
    o = m["overall"]
    lines += [
        f"| **All labels** | | {rep['count']} | {o['tp']} | {o['fp']} | {o['fn']} "
        f"| {o['precision'] or 'n/a'} | {o['recall'] or 'n/a'} |",
        "",
        f"F1 (all labels): {o['f1'] or 'n/a'}",
        "",
        "| Negative control | Bundles | False alarms |",
        "| --- | --- | --- |",
    ]
    for c, r in m["negative_controls"].items():
        lines.append(f"| {c} | {r['bundles']} | {r['false_alarms']} |")
    h = m["weight_transposition_hint"]
    lines += [
        "",
        f"Clean bundles with any false alarm: {m['clean_bundles_with_false_alarm']}",
        f"Unexpected labels: {m['unexpected_labels'] or 'none'}",
        f"WEIGHT_VARIANCE findings with a transposition hint: {h['with_hint']} / {h['findings']}",
        "",
        "Labels: non-info reconciliation findings, D&D invoice defects, and WAITING_DOCS. "
        "Synthetic data only; these numbers say the rules match the generator, not real documents.",
        "",
    ]
    return "\n".join(lines)


def write_results(rep: dict, out: str | Path) -> tuple[Path, Path]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    j, md = out / f"{RESULTS_STEM}.json", out / f"{RESULTS_STEM}.md"
    j.write_bytes((json.dumps(rep, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    md.write_bytes(_markdown(rep).encode("utf-8"))
    return j, md


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Score reconciliation against ground truth")
    ap.add_argument("--data", default="data/synthetic/v1")
    ap.add_argument("--out", default="results")
    ap.add_argument("--rates", default="data/rates.json")
    ap.add_argument("--tree", default="data/tariff_tree_subset.json")
    args = ap.parse_args(argv)
    rep = score_dataset(args.data, args.rates, args.tree)
    j, md = write_results(rep, args.out)
    o = rep["metrics"]["overall"]
    print(f"{rep['dataset_hash']}  {rep['count']} bundles")
    for err, r in rep["metrics"]["per_error_type"].items():
        print(f"  {err:<22} precision {r['precision'] or 'n/a'} recall {r['recall'] or 'n/a'}")
    print(
        f"overall precision {o['precision'] or 'n/a'} recall {o['recall'] or 'n/a'} f1 {o['f1'] or 'n/a'}"
    )
    print(f"wrote {j} and {md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
