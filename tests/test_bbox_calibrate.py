"""Bounding-box calibration picks the coordinate system the boxes are really in."""

import json
from decimal import Decimal

from freight_exceptions.bbox_calibrate import calibrate, iou, main, to_pixels

SIZE = (1275, 1650)
TRUE = [[97, 292, 271, 314], [656, 432, 791, 454], [95, 852, 127, 874], [655, 572, 692, 594]]


def norm1000(box):
    return [
        round(box[0] * 1000 / SIZE[0]),
        round(box[1] * 1000 / SIZE[1]),
        round(box[2] * 1000 / SIZE[0]),
        round(box[3] * 1000 / SIZE[1]),
    ]


def items(raws):
    return [
        {"raw": r, "true": t, "size": SIZE, "value_match": True}
        for r, t in zip(raws, TRUE, strict=True)
    ]


def test_iou():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0
    assert iou([0, 0, 10, 10], [5, 0, 15, 10]) == Decimal(50) / Decimal(150)


def test_to_pixels():
    assert to_pixels([500, 500, 1000, 1000], "norm1000", SIZE) == [
        Decimal("637.5"),
        825,
        1275,
        1650,
    ]


def test_pixel_boxes_are_recognised():
    result = calibrate(items(TRUE))
    assert result["recommended_bbox_mode"] == "pixels"
    assert result["hypotheses"]["pixels"]["hit_rate"] == "1.000"


def test_norm1000_boxes_are_recognised():
    result = calibrate(items([norm1000(b) for b in TRUE]))
    assert result["recommended_bbox_mode"] == "norm1000"
    assert result["hypotheses"]["pixels"]["hits"] == 0


def test_random_boxes_stay_untrusted():
    result = calibrate(items([[0, 0, 5, 5]] * 4))
    assert result["recommended_bbox_mode"] == "untrusted"


def test_cli_reads_run_and_rendered_boxes(tmp_path):
    run, rendered = tmp_path / "run", tmp_path / "rendered"
    (run / "bundle_0001").mkdir(parents=True)
    (rendered / "bundle_0001").mkdir(parents=True)
    (run / "run.json").write_text(
        json.dumps(
            {
                "backend": "fake",
                "model": "m",
                "model_digest": "d" * 64,
                "prompt_version": "extract_page/v1",
                "bundles": [1],
            }
        )
    )
    (run / "bundle_0001" / "02_packing_list.json").write_text(
        json.dumps(
            {
                "valid": True,
                "doc_type": "packing_list",
                "page_size": list(SIZE),
                "fields": {"quantity": {"value": "48", "bbox_raw": norm1000(TRUE[0])}},
            }
        )
    )
    (rendered / "bundle_0001" / "boxes.json").write_text(
        json.dumps(
            {
                "documents": {
                    "packing_list": {"fields": {"quantity": {"value": "48", "bbox": TRUE[0]}}}
                },
            }
        )
    )
    assert (
        main(["--run", str(run), "--rendered", str(rendered), "--out", str(tmp_path / "res")]) == 0
    )
    result = json.loads((tmp_path / "res" / "m08_bbox_calibration.json").read_text())
    assert result["recommended_bbox_mode"] == "norm1000"
    assert result["value_exact_match"] == 1
    assert "norm1000" in (tmp_path / "res" / "m08_bbox_calibration.md").read_text()
