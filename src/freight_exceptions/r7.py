"""R7: measure the review-routing signal (ADR-039) on saved E1 test outputs.

    uv run python -m freight_exceptions.r7 report --vlm data/extracted/e1-test/<candidate> \\
        --ocr data/extracted/e1-test/<baseline> --rendered data/rendered/v1 \\
        --m08 results/m08_e1.json --out results

Reads page records and the rendered boxes.json (printed values); runs no model and opens no
network. It writes only r7_review_routing.json and .md. Backend names come from the command
line (CLAUDE.md rule 15). Ratios are Decimal strings; the results have no timestamps."""

from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from . import e1
from .e1 import TEST_BUNDLES, THRESHOLDS, E1Error
from .extract import doc_type_of
from .review_route import OCR_DISAGREES, OCR_MISSING, route
from .score import ratio

STEP = "R7"
STEM = "r7_review_routing"
BUNDLES = TEST_BUNDLES


def _s(d: Optional[Decimal]) -> Optional[str]:
    return None if d is None else str(d)


def tally(flags: list[tuple[bool, bool]]) -> dict[str, Any]:
    """flags = (VLM value right, routed). Accepted = not routed."""
    n = len(flags)
    routed = sum(r for _, r in flags)
    caught = sum(r and not ok for ok, r in flags)
    accepted_correct = sum(ok and not r for ok, r in flags)
    return {
        "routed": routed,
        "share": _s(ratio(routed, n)),
        "caught": caught,
        "accepted": n - routed,
        "accepted_correct": accepted_correct,
        "accepted_accuracy": _s(ratio(accepted_correct, n - routed)),
    }


def load_pages(run: Path, bundle: int) -> list[dict[str, Any]]:
    """The saved page records of one bundle; the document type comes from the file name."""
    folder = run / f"bundle_{bundle:04d}"
    pages = []
    for path in sorted(folder.glob("*.json")):
        doc_type = doc_type_of(path)
        page = json.loads(path.read_text())
        pages.append({"doc_id": f"{folder.name}:{doc_type}", **page, "doc_type": doc_type})
    return pages


def _rows(run: Path, rendered: Path, bundles: list[int]) -> list[dict]:
    rows, _, missing = e1.field_rows(run, rendered, bundles)
    if missing:
        raise E1Error(f"{run}: {len(missing)} pages missing (first: {missing[0]})")
    return rows


OCR_SIGNALS = (OCR_DISAGREES, OCR_MISSING)
CAUGHT_BY = (
    "ocr_signals",
    "reconciliation_only_injected_bundle",
    "reconciliation_only_clean_bundle",
    "not_caught",
)


def injected_bundles(truth: Path, bundles: list[int]) -> set[int]:
    """Bundles that carry an injected error. Only the `injected` list of ground_truth.json is
    read, and only to split the report; routing never sees it."""
    out = set()
    for n in bundles:
        path = truth / f"bundle_{n:04d}" / "ground_truth.json"
        if not path.exists():
            raise E1Error(f"{path}: ground_truth.json missing")
        if json.loads(path.read_text())["injected"]:
            out.add(n)
    return out


def caught_by(reasons: list[str], injected: bool) -> str:
    if any(x in OCR_SIGNALS for x in reasons):
        return CAUGHT_BY[0]
    if reasons:
        return CAUGHT_BY[1] if injected else CAUGHT_BY[2]
    return CAUGHT_BY[3]


def build(
    vlm: Path,
    ocr: Path,
    rendered: Path,
    bundles: list[int],
    m08: Optional[dict[str, Any]] = None,
    *,
    truth: Path,
) -> dict[str, Any]:
    injected = injected_bundles(truth, bundles)
    vlm_rows = _rows(vlm, rendered, bundles)
    ocr_rows = {(r["bundle"], r["doc_type"], r["field"]): r for r in _rows(ocr, rendered, bundles)}
    routed: dict[tuple[int, str, str], list[str]] = {}
    for n in bundles:
        for (doc_type, name), reasons in route(load_pages(vlm, n), load_pages(ocr, n)).items():
            routed[(n, doc_type, name)] = reasons

    items = []
    for r in vlm_rows:
        key = (r["bundle"], r["doc_type"], r["field"])
        items.append((r, ocr_rows[key], routed.get(key, [])))

    def flags(pick) -> list[tuple[bool, bool]]:
        return [(v["norm_ok"], pick(v, o, reasons)) for v, o, reasons in items]

    reason_names = sorted({x for _, _, reasons in items for x in reasons})
    by_reason = {
        name: tally(flags(lambda v, o, reasons, name=name: name in reasons))
        for name in reason_names
    }
    tesseract = []
    for t in THRESHOLDS:
        low = lambda v, o, reasons, t=t: o["value"] is None or o["confidence"] < Decimal(t)  # noqa: E731
        tesseract.append({"threshold": t, **tally(flags(low))})
    errors = sorted(
        (
            {
                "bundle": v["bundle"],
                "doc_type": v["doc_type"],
                "field": v["field"],
                "vlm_value": v["value"],
                "ocr_value": o["value"],
                "reasons": reasons,
                "caught": bool(reasons),
                "caught_by": caught_by(reasons, v["bundle"] in injected),
                "injected_bundle": v["bundle"] in injected,
            }
            for v, o, reasons in items
            if not v["norm_ok"]
        ),
        key=lambda e: (e["bundle"], e["doc_type"], e["field"]),
    )
    return {
        "step": STEP,
        "question": "Does a second reading plus the cross-document checks route the VLM's errors?",
        "split": {"bundles": f"{bundles[0]}-{bundles[-1]}", "fields": len(items)},
        "vlm_errors": len(errors),
        "ocr_signals": {
            "rule": "headline: route when OCR is missing or OCR disagrees (no check used)",
            **tally(flags(lambda v, o, reasons: any(x in OCR_SIGNALS for x in reasons))),
        },
        "caught_split": {k: sum(e["caught_by"] == k for e in errors) for k in CAUGHT_BY},
        "injected_bundles": len(injected),
        "primary": {
            "rule": "any signal: OCR is missing, OCR disagrees, or a cross-document check fails",
            **tally(flags(lambda v, o, reasons: bool(reasons))),
        },
        "secondary_missing_does_not_route": {
            "rule": "as primary, but a missing OCR value alone does not route",
            **tally(flags(lambda v, o, reasons: any(x != OCR_MISSING for x in reasons))),
        },
        "by_reason": by_reason,
        "tesseract_confidence": tesseract,
        "m08_confidence_routing": None
        if m08 is None
        else {
            "baseline_tesseract": m08["baseline"]["routing"],
            "candidate_vlm": m08["candidate"]["routing"],
        },
        "errors": errors,
    }


# ---------------------------------------------------------------- report text


def _line(label: str, t: dict[str, Any], errors: int) -> str:
    return (
        f"| {label} | {t['routed']} | {t['share']} | {t['caught']} of {errors} | "
        f"{t['accepted_correct']} of {t['accepted']} ({t['accepted_accuracy']}) |"
    )


def markdown(r: dict[str, Any]) -> str:
    n = r["vlm_errors"]
    head = "| Rule | Routed | Share of fields | VLM errors caught | Accepted right (accuracy) |"
    sep = "| --- | --- | --- | --- | --- |"
    lines = [
        "# R7 - Review-routing signal (D36)",
        "",
        f"Bundles {r['split']['bundles']}, {r['split']['fields']} printed fields; saved E1 "
        f"outputs only, no model run. The VLM made {n} errors (normalised, E1 scoring).",
        "",
        "## Facts",
        "",
        "Headline is the OCR signal alone; the all-signal line is next to it.",
        "",
        head,
        sep,
        _line("Headline: OCR missing or OCR disagrees", r["ocr_signals"], n),
        _line("Primary: all signals (OCR or a check)", r["primary"], n),
        _line(
            "Secondary: missing OCR does not route",
            r["secondary_missing_does_not_route"],
            n,
        ),
        "",
        f"Where the {n} VLM errors were caught ({r['injected_bundles']} bundles carry an "
        "injected error):",
        "",
        "| Caught by | VLM errors |",
        "| --- | --- |",
        *[f"| {k} | {v} |" for k, v in r["caught_split"].items()],
        "",
        "Per reason (each routes alone; a field can carry several reasons):",
        "",
        head,
        sep,
        *[_line(name, t, n) for name, t in r["by_reason"].items()],
        "",
        "Baseline: route a VLM field when Tesseract's value is missing or its confidence is "
        "below the threshold (P50: confidences are uncalibrated):",
        "",
        head.replace("Rule", "Threshold"),
        sep,
        *[_line(t["threshold"], t, n) for t in r["tesseract_confidence"]],
        "",
    ]
    m = r["m08_confidence_routing"]
    if m is not None:
        lines += ["M08.2 confidence routing (quoted from results/m08_e1.json, not recomputed):", ""]
        for who, rows in (("Tesseract", m["baseline_tesseract"]), ("VLM", m["candidate_vlm"])):
            for x in rows:
                lines.append(
                    f"- {who}, threshold {x['threshold']}: review {x['review']} "
                    f"({x['review_share']}), accepted accuracy {x['accepted_accuracy']}"
                )
        lines.append("")
    lines += [
        f"VLM errors: {n}; the list with reasons, both values and the bundle is in "
        "`r7_review_routing.json` (`errors`).",
        "",
        "## Assumptions and limits",
        "",
        "- The rules were fixed in ADR-039 before this measurement; no threshold exists.",
        "- Failed checks on a correctly read field (a bundle with an injected error) count as "
        "routed: that is review work, not a miss.",
        "- Accepted accuracy is the share of unrouted VLM fields that are right.",
        "- Measured on the E1 test bundles 101-200. The rules were fixed before the first "
        "measurement from existing code (E1 normaliser, reconcile rules); there is no separate "
        "held-out set, so the number may be optimistic.",
        "- Reconciliation-only catches are split by whether the bundle carries an injected error "
        "(from the `injected` list of ground_truth.json, used only for this split).",
        "- One synthetic split; no confidence interval is claimed.",
        "",
        "## Recommendations",
        "",
        "- Wiring into the case pipeline and the API is not done; M16.1 will expose `route()`.",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- command line


def _dump(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")


def _check_run(run: Path) -> None:
    if e1.run_info(run).get("split") != "test" or e1._bundles_of(run) != BUNDLES:
        raise E1Error(f"{run}: R7 needs a test-split run of bundles {BUNDLES[0]}-{BUNDLES[-1]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="R7: measure the review-routing signal")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("report")
    rp.add_argument("--vlm", required=True, help="candidate run folder (the extractor routed)")
    rp.add_argument("--ocr", required=True, help="baseline run folder (the second reading)")
    rp.add_argument("--rendered", default="data/rendered/v1")
    rp.add_argument("--truth", default="data/synthetic/v1", help="folder with ground_truth.json")
    rp.add_argument("--m08", default="results/m08_e1.json")
    rp.add_argument("--out", default="results")
    args = ap.parse_args(argv)
    try:
        vlm, ocr = Path(args.vlm), Path(args.ocr)
        for run in (vlm, ocr):
            _check_run(run)
        m08_path = Path(args.m08)
        m08 = json.loads(m08_path.read_text()) if m08_path.exists() else None
        result = build(vlm, ocr, Path(args.rendered), BUNDLES, m08, truth=Path(args.truth))
        out = Path(args.out)
        _dump(out / f"{STEM}.json", result)
        md = markdown(result)
        (out / f"{STEM}.md").write_text(md)
    except E1Error as e:
        print(f"error: {e}")
        return 2
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
