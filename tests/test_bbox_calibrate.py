"""Bounding-box calibration picks the coordinate system the boxes are really in."""

import json
from decimal import Decimal

import pytest

from freight_exceptions.bbox_calibrate import calibrate, iou, main, pairs, to_pixels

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


SENT = (791, 1024)  # --max-side 1024 on a 1275x1650 page


def downscaled(box):
    """A box in the pixels of the image the model saw."""
    return [
        round(box[0] * SENT[0] / SIZE[0]),
        round(box[1] * SENT[1] / SIZE[1]),
        round(box[2] * SENT[0] / SIZE[0]),
        round(box[3] * SENT[1] / SIZE[1]),
    ]


def test_to_pixels_scales_pixel_boxes_from_the_size_sent():
    assert to_pixels([100, 200, 300, 220], "pixels", SIZE, SENT) == [
        Decimal(100) * 1275 / 791,
        Decimal(200) * 1650 / 1024,
        Decimal(300) * 1275 / 791,
        Decimal(220) * 1650 / 1024,
    ]
    assert to_pixels([100, 200, 300, 220], "pixels", SIZE, SIZE) == [100, 200, 300, 220]
    assert to_pixels([100, 200, 300, 220], "pixels", SIZE) == [100, 200, 300, 220]
    # normalised boxes do not depend on the size sent
    assert to_pixels([500, 500, 1000, 1000], "norm1000", SIZE, SENT) == to_pixels(
        [500, 500, 1000, 1000], "norm1000", SIZE
    )


def test_downscaled_pixel_boxes_are_recognised_as_pixels():
    its = [
        {"raw": downscaled(t), "true": t, "size": SIZE, "sent": SENT, "value_match": True}
        for t in TRUE
    ]
    result = calibrate(its)
    assert result["recommended_bbox_mode"] == "pixels"
    assert result["hypotheses"]["pixels"]["hits"] == len(TRUE)


def _page(run, rendered, extra):
    (run / "bundle_0001").mkdir(parents=True, exist_ok=True)
    (rendered / "bundle_0001").mkdir(parents=True, exist_ok=True)
    page = {
        "valid": True,
        "doc_type": "packing_list",
        "page_size": list(SIZE),
        "fields": {"quantity": {"value": "48", "bbox_raw": downscaled(TRUE[0])}},
        **extra,
    }
    (run / "bundle_0001" / "02_packing_list.json").write_text(json.dumps(page))
    truth = {
        "documents": {"packing_list": {"fields": {"quantity": {"value": "48", "bbox": TRUE[0]}}}}
    }
    (rendered / "bundle_0001" / "boxes.json").write_text(json.dumps(truth))


def test_pairs_use_the_size_recorded_on_the_page(tmp_path):
    run, rendered = tmp_path / "run", tmp_path / "rendered"
    _page(run, rendered, {"max_side": 1024, "image_size_sent": list(SENT)})
    [pair] = pairs(run, rendered)
    assert pair["sent"] == SENT and pair["size"] == SIZE
    assert calibrate([pair])["hypotheses"]["pixels"]["hits"] == 1


def test_pairs_of_a_run_before_downscaling_use_the_page_size(tmp_path):
    run, rendered = tmp_path / "run", tmp_path / "rendered"
    _page(run, rendered, {})  # M08.1 trial pages have neither key
    [pair] = pairs(run, rendered)
    assert pair["sent"] == SIZE


def test_pairs_refuse_a_downscaled_page_without_the_size_sent(tmp_path):
    run, rendered = tmp_path / "run", tmp_path / "rendered"
    _page(run, rendered, {"max_side": 1024})
    with pytest.raises(ValueError, match="image_size_sent"):
        pairs(run, rendered)
