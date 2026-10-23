"""Which coordinate system are a backend's boxes in? (M08.1, ADR-017)

    uv run python -m freight_exceptions.bbox_calibrate \\
        --run data/extracted/trial --rendered data/rendered/v1 --out results

Scoring side only: reads an extraction run and the rendered boxes.json (never sent to a
model). For every field with a raw model box it computes the IoU against the printed-value
box under each hypothesis (pixels of the image sent, 0-1000 normalised, 0-1 normalised) and reports the
median IoU and the hit rate (IoU >= 0.5). It also reports the median ratio of true to raw
coordinates per axis, which shows a plain scaling (for example a resized input image).
A mode is recommended only when its hit rate reaches MIN_HIT_RATE; otherwise boxes stay
untrusted. Ratios are Decimal strings; the report has no timestamps."""

from __future__ import annotations

import argparse
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median
from typing import Any, Optional

HYPOTHESES = ("pixels", "norm1000", "norm1")
HIT_IOU = Decimal("0.5")
MIN_HIT_RATE = Decimal("0.5")
Q = Decimal("0.001")


def to_pixels(
    raw: list, hypothesis: str, size: tuple[int, int], sent: Optional[tuple[int, int]] = None
) -> list[Decimal]:
    """Model box -> page pixels. `sent` is the size of the image the model saw (default: the
    page size); a pixel box is in that image's pixels, so it is scaled up to the page."""
    w, h = (Decimal(size[0]), Decimal(size[1]))
    x0, y0, x1, y1 = (Decimal(str(v)) for v in raw)
    if hypothesis == "pixels":
        if sent is None or tuple(sent) == tuple(size):
            return [x0, y0, x1, y1]
        sw, sh = Decimal(sent[0]), Decimal(sent[1])
        return [x0 * w / sw, y0 * h / sh, x1 * w / sw, y1 * h / sh]
    scale = Decimal(1000) if hypothesis == "norm1000" else Decimal(1)
    return [x0 * w / scale, y0 * h / scale, x1 * w / scale, y1 * h / scale]


def iou(a: list, b: list) -> Decimal:
    a = [Decimal(str(v)) for v in a]
    b = [Decimal(str(v)) for v in b]
    ix = max(Decimal(0), min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(Decimal(0), min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    area_a = max(Decimal(0), a[2] - a[0]) * max(Decimal(0), a[3] - a[1])
    area_b = max(Decimal(0), b[2] - b[0]) * max(Decimal(0), b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else Decimal(0)


def _q(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value.quantize(Q, ROUND_HALF_UP))


def pairs(run: Path, rendered: Path) -> list[dict[str, Any]]:
    """(raw box, true box, page size, value match) for every field that has both boxes."""
    out = []
    for page_file in sorted(run.glob("bundle_*/*.json")):
        page = json.loads(page_file.read_text())
        if not page.get("valid"):
            continue
        size = tuple(page["page_size"])
        if page.get("image_size_sent"):
            sent = tuple(page["image_size_sent"])
        elif page.get("max_side"):  # downscaled, but the size sent was not recorded
            raise ValueError(f"{page_file}: max_side {page['max_side']} but no image_size_sent")
        else:  # a run made before downscaling existed: the full page was sent
            sent = size
        boxes = json.loads((rendered / page_file.parent.name / "boxes.json").read_text())
        truth = boxes["documents"].get(page["doc_type"], {}).get("fields", {})
        for name, f in page["fields"].items():
            if "bbox_raw" not in f or name not in truth:
                continue
            out.append(
                {
                    "raw": f["bbox_raw"],
                    "true": truth[name]["bbox"],
                    "size": size,
                    "sent": sent,
                    "value_match": f["value"] == truth[name]["value"],
                }
            )
    return out


def calibrate(items: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {"boxes": len(items), "hypotheses": {}}
    for hyp in HYPOTHESES:
        scores = [iou(to_pixels(i["raw"], hyp, i["size"], i.get("sent")), i["true"]) for i in items]
        hits = sum(s >= HIT_IOU for s in scores)
        result["hypotheses"][hyp] = {
            "median_iou": _q(median(scores)) if scores else None,
            "hit_rate": _q(Decimal(hits) / len(scores)) if scores else None,
            "hits": hits,
        }
    ratios_x = [
        Decimal(i["true"][k]) / Decimal(str(i["raw"][k]))
        for i in items
        for k in (0, 2)
        if i["raw"][k]
    ]
    ratios_y = [
        Decimal(i["true"][k]) / Decimal(str(i["raw"][k]))
        for i in items
        for k in (1, 3)
        if i["raw"][k]
    ]
    result["median_true_over_raw_x"] = _q(median(ratios_x)) if ratios_x else None
    result["median_true_over_raw_y"] = _q(median(ratios_y)) if ratios_y else None
    result["value_exact_match"] = sum(i["value_match"] for i in items)
    best = None
    for hyp in HYPOTHESES:
        rate = result["hypotheses"][hyp]["hit_rate"]
        if rate is not None and Decimal(rate) >= MIN_HIT_RATE:
            if best is None or Decimal(rate) > Decimal(result["hypotheses"][best]["hit_rate"]):
                best = hyp
    result["recommended_bbox_mode"] = best or "untrusted"
    return result


def to_markdown(result: dict[str, Any], run_info: dict[str, Any]) -> str:
    lines = [
        "# M08.1 bounding-box calibration",
        "",
        f"Run: backend `{run_info['backend']}`, model `{run_info['model']}`, "
        f"digest `{run_info['model_digest'][:12]}`, prompt `{run_info['prompt_version']}`, "
        f"bundles {run_info['bundles'][0]}-{run_info['bundles'][-1]}.",
        "",
        f"Boxes compared: {result['boxes']} (fields with a model box and a rendered box).",
        f"Hit = IoU >= {HIT_IOU}. A mode is recommended only at hit rate >= {MIN_HIT_RATE}.",
        "",
        "| Hypothesis | Median IoU | Hit rate | Hits |",
        "| --- | --- | --- | --- |",
    ]
    for hyp, r in result["hypotheses"].items():
        lines.append(f"| {hyp} | {r['median_iou']} | {r['hit_rate']} | {r['hits']} |")
    lines += [
        "",
        f"Median true/raw coordinate ratio: x {result['median_true_over_raw_x']}, "
        f"y {result['median_true_over_raw_y']}.",
        f"Values exactly equal to the printed value (on these boxes): "
        f"{result['value_exact_match']} / {result['boxes']}.",
        "",
        f"**Recommended BBOX_MODE: `{result['recommended_bbox_mode']}`**",
        "",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Find the coordinate system of model boxes")
    ap.add_argument("--run", required=True)
    ap.add_argument("--rendered", default="data/rendered/v1")
    ap.add_argument("--out", default="results")
    ap.add_argument("--stem", default="m08_bbox_calibration")
    args = ap.parse_args(argv)
    run = Path(args.run)
    run_info = json.loads((run / "run.json").read_text())
    result = calibrate(pairs(run, Path(args.rendered)))
    result["run"] = {
        k: run_info[k] for k in ("backend", "model", "model_digest", "prompt_version", "bundles")
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{args.stem}.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    (out / f"{args.stem}.md").write_text(to_markdown(result, run_info))
    print(to_markdown(result, run_info))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
