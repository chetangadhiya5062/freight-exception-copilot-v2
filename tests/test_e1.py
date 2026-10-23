"""E1 scoring: normalisation, hand-computed metrics, the size rule and the report guards."""

import builtins
import io
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image

from freight_exceptions import e1
from freight_exceptions.e1 import E1Error, choose_size, field_rows, normalise, sweep
from freight_exceptions.extract import FIELDS, run
from freight_exceptions.modelio import FakeBackend, api_cost_usd

GOLD = {
    "consignee": "Example Importer 1 LLC",
    "container_no": "ZXSU6289844",
    "country_of_origin": "TH",
    "gross_weight_kg": "2479",
    "hts_code": "8471.50.0150",
    "net_weight_kg": "2304",
    "quantity": "48",
    "total_value_usd": "397256.64",
}
BOX = [100, 100, 200, 200]
DOCS = (("01_commercial_invoice", "commercial_invoice"), ("02_packing_list", "packing_list"))
SECRET = "Secret Truth Importer 999 LLC"


def make_rendered(root: Path, bundles, noise=("heavy", "none"), layout="A", png_size=None):
    for n in bundles:
        folder = root / f"bundle_{n:04d}"
        folder.mkdir(parents=True)
        docs = {}
        for (stem, doc_type), level in zip(DOCS, noise, strict=True):
            if png_size:
                Image.new("RGB", png_size, "white").save(folder / f"{stem}.png")
            else:
                (folder / f"{stem}.png").write_bytes(b"")
            docs[doc_type] = {
                "noise": {"level": level},
                "fields": {f: {"value": GOLD[f], "bbox": BOX, "page": 1} for f in FIELDS[doc_type]},
            }
        (folder / "boxes.json").write_text(json.dumps({"layout": layout, "documents": docs}))
        truth = {"fields": {"commercial_invoice": {"consignee": SECRET}}}
        (folder / "ground_truth.json").write_text(json.dumps(truth))
    return root


def page(doc_type, values=None, boxes=None, conf=None, seconds="1.000", error=None, **kw):
    values = values if values is not None else {f: GOLD[f] for f in FIELDS[doc_type]}
    fields = {}
    if error is None:
        for f in FIELDS[doc_type]:
            item = {"page": 1, "value": values.get(f), "confidence": (conf or {}).get(f, "0.9")}
            box = (boxes or {}).get(f, BOX)
            if box is not None:
                item["bbox"] = box
            fields[f] = item
    record = {
        "backend": "fake",
        "model": "m",
        "model_digest": "d",
        "prompt_version": "extract_page/v1",
        "prompt_sha256": "s",
        "seconds": seconds,
        "valid": error is None,
        "error": error,
        "thinking_leaked": False,
        "image_size_sent": [1275, 1650],
        "fields": fields,
    }
    if error is None:
        record["bbox_mode"] = "pixels"
    record.update(kw)
    return record


def write_run(run_dir: Path, bundles, split="test", max_side=0, pages=None, skip=()):
    for n in bundles:
        for stem, doc_type in DOCS:
            if (n, stem) in skip:
                continue
            rec = {"max_side": max_side, **((pages or {}).get((n, stem)) or page(doc_type))}
            path = run_dir / f"bundle_{n:04d}" / f"{stem}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(rec))
    config = {"backend": "fake", "bbox_mode": "pixels", "max_side": max_side, "split": split}
    (run_dir / "run_config.json").write_text(json.dumps(config))
    (run_dir / "run.json").write_text(json.dumps({"bundles": list(bundles)}))
    return run_dir


def sweep_file(tmp_path, chosen=1024, tuned_backend="fake", digest="d"):
    """A sweep result plus the tuned run's page folder in tmp_path / "sweep-runs"."""
    run_name = f"fake-{chosen}"
    tuned = tmp_path / "sweep-runs" / run_name / "bundle_0006"
    tuned.mkdir(parents=True, exist_ok=True)
    (tuned / "01_commercial_invoice.json").write_text(
        json.dumps(page("commercial_invoice", model_digest=digest))
    )
    path = tmp_path / "sweep.json"
    sweep = {
        "chosen_max_side": chosen,
        "tuned_backend": tuned_backend,
        "runs": [{"run": run_name, "backend": "fake", "max_side": chosen}],
    }
    path.write_text(json.dumps(sweep))
    return path


def runs_of(sweep_path):
    return sweep_path.parent / "sweep-runs"


def report(base, cand, sweep_path, rendered, sweep_runs=None):
    return e1.report(base, cand, sweep_path, rendered, sweep_runs or runs_of(sweep_path))


@pytest.mark.parametrize(
    "field, value, expected",
    [
        ("container_no", "zxsu6 289844", "ZXSU6289844"),
        ("bl_number", " EXOC 9723868 ", "EXOC9723868"),
        ("hts_code", "8471.50. 0150", "8471.50.0150"),
        ("hts_code", "8471500150", "8471500150"),
        ("gross_weight_kg", "2,479", "2479"),
        ("quantity", " 48 ", "48"),
        ("total_value_usd", "$397,256.64", "397256.64"),
        ("total_value_usd", "USD 397256.640", "397256.64"),
        ("total_value_usd", "1E+2", "100"),
        ("total_value_usd", "about 400k", "about 400k"),
        ("consignee", "Example  Importer 569\nLLC", "Example Importer 569 LLC"),
        ("consignee", "EXAMPLE IMPORTER", "EXAMPLE IMPORTER"),
        ("discharged_on", " 2026-09-07", "2026-09-07"),
        ("consignee", None, None),
    ],
)
def test_normalise(field, value, expected):
    assert normalise(field, value) == expected


def test_normalisation_keeps_case_and_dots():
    assert normalise("consignee", "Example") != normalise("consignee", "EXAMPLE")
    assert normalise("hts_code", "8471500150") != normalise("hts_code", "8471.50.0150")


def hand_run(tmp_path):
    """One bundle, 11 fields. CI: container spaced and money with $ and comma (raw wrong,
    normalised right), quantity wrong, consignee null; PL page failed validation."""
    rendered = make_rendered(tmp_path / "rendered", [1])
    ci_values = {
        **{f: GOLD[f] for f in FIELDS["commercial_invoice"]},
        "container_no": "ZXSU6 289844",
        "total_value_usd": "$397,256.64",
        "quantity": "47",
        "consignee": None,
    }
    ci = page(
        "commercial_invoice",
        values=ci_values,
        boxes={"total_value_usd": [150, 100, 250, 200], "quantity": None, "consignee": None},
        conf={"container_no": "0.95", "total_value_usd": "0.85", "quantity": "0.99"},
        seconds="2.000",
    )
    pl = page("packing_list", error="schema: 1 errors: Field required", seconds="4.000")
    runs = write_run(
        tmp_path / "run",
        [1],
        pages={(1, "01_commercial_invoice"): ci, (1, "02_packing_list"): pl},
    )
    return runs, rendered


def test_metrics_hand_computed(tmp_path):
    runs, rendered = hand_run(tmp_path)
    result, rows, _ = e1.backend_result(runs, rendered, [1])
    o = result["overall"]
    assert (o["fields"], o["raw_correct"], o["norm_correct"]) == (11, 3, 5)
    assert (o["raw_accuracy"], o["norm_accuracy"]) == ("0.273", "0.455")
    # IoU 1 on 4 fields, 1/3 on total_value_usd, no box on quantity and consignee
    assert (o["with_box"], o["box_hits"], o["box_hit_rate"], o["median_iou"]) == (
        5,
        4,
        "0.364",
        "1.000",
    )
    assert result["f1_normalised"] == {
        "tp": 5,
        "predicted": 6,
        "gold": 11,
        "precision": "0.833",
        "recall": "0.455",
        "f1": "0.588",
    }
    ci, pl = result["by_doc_type"]["commercial_invoice"], result["by_doc_type"]["packing_list"]
    assert (ci["fields"], ci["raw_accuracy"], ci["norm_accuracy"]) == (7, "0.429", "0.714")
    assert (pl["fields"], pl["raw_correct"], pl["norm_correct"]) == (4, 0, 0)
    assert result["by_noise"]["heavy"]["norm_correct"] == 5
    assert result["by_noise"]["none"]["norm_correct"] == 0
    assert result["by_layout"]["A"]["fields"] == 11
    assert result["by_field"]["container_no"]["raw_correct"] == 0
    assert result["by_field"]["container_no"]["norm_correct"] == 1


def test_routing_hand_computed(tmp_path):
    runs, rendered = hand_run(tmp_path)
    result, _, _ = e1.backend_result(runs, rendered, [1])
    by_t = {r["threshold"]: r for r in result["routing"]}
    assert (by_t["0.5"]["accepted"], by_t["0.5"]["accepted_correct"]) == (6, 5)
    assert (by_t["0.5"]["review_share"], by_t["0.5"]["accepted_accuracy"]) == ("0.455", "0.833")
    assert (by_t["0.9"]["accepted"], by_t["0.9"]["review_share"]) == (5, "0.545")
    assert by_t["0.9"]["accepted_accuracy"] == "0.800"
    assert (by_t["0.95"]["accepted"], by_t["0.95"]["accepted_accuracy"]) == (2, "0.500")


def test_error_pages_count_as_wrong_and_as_errors(tmp_path):
    runs, rendered = hand_run(tmp_path)
    result, rows, _ = e1.backend_result(runs, rendered, [1])
    pl_rows = [r for r in rows if r["doc_type"] == "packing_list"]
    assert len(pl_rows) == 4 and not any(r["norm_ok"] for r in pl_rows)
    p = result["pages"]
    assert (p["pages"], p["pages_valid"], p["pages_error"]) == (2, 1, 1)
    assert p["page_errors_by_kind"] == {"schema": 1}
    assert (p["seconds_per_page_mean"], p["seconds_per_page_median"]) == ("3.000", "3.000")
    assert (p["seconds_total"], p["seconds_per_page_max"]) == ("6.000", "4.000")


@pytest.mark.parametrize(
    "text, kind",
    [
        ("schema: 2 errors: x", "schema"),
        ("timed out after 120s", "timeout"),
        ("output cut at 2048 tokens or the context limit", "output_cut"),
        ("connection failed: refused", "other"),
    ],
)
def test_error_kind(text, kind):
    assert e1.error_kind(text) == kind


def size_row(max_side, acc, hit, errors=0):
    return {"max_side": max_side, "norm_accuracy": acc, "box_hit_rate": hit, "pages_error": errors}


def test_size_rule_picks_smallest_within_margins():
    runs = [
        size_row(0, "0.900", "0.900"),
        size_row(1280, "0.895", "0.890"),
        size_row(1024, "0.891", "0.885"),
        size_row(768, "0.850", "0.900"),
    ]
    assert choose_size(runs) == 1024


def test_size_rule_rejects_more_page_errors_and_low_hit_rate():
    runs = [
        size_row(0, "0.900", "0.900"),
        size_row(1280, "0.900", "0.890"),
        size_row(1024, "0.950", "0.950", errors=1),
        size_row(768, "0.950", "0.879"),
    ]
    assert choose_size(runs) == 1280


def test_size_rule_falls_back_to_full_size():
    runs = [size_row(0, "0.900", "0.900"), size_row(1024, "0.889", "0.900")]
    assert choose_size(runs) == 0
    with pytest.raises(E1Error, match="full-size"):
        choose_size([size_row(1024, "0.9", "0.9")])


def test_sweep_end_to_end_with_resized_pages(tmp_path):
    """extract.run at two sizes with a fake that answers in sent-image pixels, then sweep."""
    rendered = make_rendered(tmp_path / "rendered", [1, 2], png_size=(1275, 1650))

    def answer(req):
        with Image.open(io.BytesIO(req.image_png)) as im:
            w, h = im.size
        sx, sy = w / 1275, h / 1650
        box = [round(BOX[0] * sx), round(BOX[1] * sy), round(BOX[2] * sx), round(BOX[3] * sy)]
        fields = {f: {"value": GOLD[f], "bbox": box, "confidence": "0.9"} for f in req.fields}
        return json.dumps({"fields": fields})

    for side in (0, 640):
        backend = FakeBackend(responses=answer, bbox_units="pixels")
        run(rendered, [1, 2], tmp_path / "runs" / f"fake-{side}", backend, "pixels", max_side=side)
    result = sweep(tmp_path / "runs", rendered, "fake")
    by_side = {r["max_side"]: r for r in result["runs"]}
    assert by_side[640]["image_size_sent"] == [495, 640]
    assert by_side[0]["image_size_sent"] == [1275, 1650]
    for r in by_side.values():
        assert (r["fields"], r["norm_accuracy"], r["box_hit_rate"]) == (22, "1.000", "1.000")
    assert result["chosen_max_side"] == 640
    assert [r["max_side"] for r in result["runs"]] == [0, 640]


def test_sweep_refuses_test_bundles(tmp_path):
    rendered = make_rendered(tmp_path / "rendered", [101])
    write_run(tmp_path / "runs" / "fake-0", [101], split="test")
    with pytest.raises(E1Error, match="dev bundles"):
        sweep(tmp_path / "runs", rendered, "fake")


@pytest.fixture
def test_split(tmp_path):
    rendered = make_rendered(tmp_path / "rendered", e1.TEST_BUNDLES)
    base = write_run(tmp_path / "ocr", e1.TEST_BUNDLES, max_side=0)
    spaced = page("commercial_invoice", values={**GOLD, "container_no": "ZXSU6 289844"})
    cand = write_run(
        tmp_path / "vlm",
        e1.TEST_BUNDLES,
        max_side=1024,
        pages={(101, "01_commercial_invoice"): spaced},
    )
    return rendered, base, cand, sweep_file(tmp_path)


def test_report_on_complete_test_split(test_split):
    rendered, base, cand, sweep_path = test_split
    r = report(base, cand, sweep_path, rendered)
    assert r["split"] == {"bundles": "101-200", "pages": 200, "fields": 1100}
    assert r["candidate"]["overall"]["raw_correct"] == 1099
    assert r["candidate"]["overall"]["norm_correct"] == 1100
    assert r["comparison"]["raw_accuracy_points"] == "-0.1"
    assert r["comparison"]["norm_accuracy_points"] == "0.0"
    assert r["comparison"]["paired_fields_normalised"]["both_right"] == 1100
    assert r["size"]["candidate_max_side"] == 1024


def test_report_refuses_incomplete_run(test_split, tmp_path):
    rendered, base, _, sweep_path = test_split
    cand = write_run(
        tmp_path / "vlm-part", e1.TEST_BUNDLES, max_side=1024, skip={(150, "02_packing_list")}
    )
    with pytest.raises(E1Error, match="1 of 200 pages missing"):
        report(base, cand, sweep_path, rendered)


def test_report_refuses_unfinished_run(test_split):
    rendered, base, cand, sweep_path = test_split
    (cand / "run.json").unlink()
    with pytest.raises(E1Error, match="not finished"):
        report(base, cand, sweep_path, rendered)


def test_report_refuses_dev_runs(tmp_path):
    rendered = make_rendered(tmp_path / "rendered", [1, 2])
    base = write_run(tmp_path / "ocr", [1, 2], split="dev")
    cand = write_run(tmp_path / "vlm", [1, 2], split="dev", max_side=1024)
    with pytest.raises(E1Error, match="test-split run"):
        report(base, cand, sweep_file(tmp_path), rendered)


def test_report_refuses_size_not_chosen_on_dev(test_split, tmp_path):
    rendered, base, cand, _ = test_split
    with pytest.raises(E1Error, match="not the size the sweep chose"):
        report(base, cand, sweep_file(tmp_path, chosen=768), rendered)
    with pytest.raises(E1Error, match="missing"):
        report(base, cand, tmp_path / "nope.json", rendered)


def test_report_refuses_tuned_baseline(test_split, tmp_path):
    rendered, _, cand, sweep_path = test_split
    base = write_run(tmp_path / "ocr-small", e1.TEST_BUNDLES, max_side=1024)
    with pytest.raises(E1Error, match="full size"):
        report(base, cand, sweep_path, rendered)


def test_report_refuses_mixed_model_digests(test_split, tmp_path):
    rendered, base, _, sweep_path = test_split
    other = page("packing_list", model_digest="other")
    cand = write_run(
        tmp_path / "vlm-mixed",
        e1.TEST_BUNDLES,
        max_side=1024,
        pages={(120, "02_packing_list"): other},
    )
    with pytest.raises(E1Error, match="model_digest"):
        report(base, cand, sweep_path, rendered)


def test_preflight(tmp_path):
    assert e1.preflight(sweep_file(tmp_path, 1024), "1024") == 1024
    with pytest.raises(E1Error, match="not the size"):
        e1.preflight(sweep_file(tmp_path, 1024), "unset")


def test_cli_writes_byte_stable_results_without_floats_or_truth(test_split, tmp_path, monkeypatch):
    rendered, base, cand, sweep_path = test_split
    args = ["report", "--baseline", str(base), "--candidate", str(cand)]
    args += ["--sweep", str(sweep_path), "--sweep-runs", str(runs_of(sweep_path))]
    args += ["--rendered", str(rendered)]
    opened = []
    real_open, real_io_open = builtins.open, io.open

    def spy(file, *a, **kw):
        opened.append(str(file))
        return real_open(file, *a, **kw)

    def io_spy(file, *a, **kw):
        opened.append(str(file))
        return real_io_open(file, *a, **kw)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", io_spy)
    assert e1.main(args + ["--out", str(tmp_path / "a")]) == 0
    monkeypatch.undo()
    assert any(Path(p).name == "boxes.json" for p in opened)
    assert not [p for p in opened if Path(p).name == "ground_truth.json"]
    assert e1.main(args + ["--out", str(tmp_path / "b")]) == 0
    for name in ("m08_e1.json", "m08_e1.md"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()

    def no_float(text):
        raise AssertionError(f"float in results: {text}")

    json.loads((tmp_path / "a" / "m08_e1.json").read_text(), parse_float=no_float)
    md = (tmp_path / "a" / "m08_e1.md").read_text()
    assert "## Facts" in md and "## Assumptions and limits" in md
    assert SECRET not in md


def test_cli_refusal_exits_2(test_split, tmp_path, capsys):
    rendered, base, _, sweep_path = test_split
    args = ["report", "--baseline", str(base), "--candidate", str(tmp_path / "none")]
    args += ["--sweep", str(sweep_path), "--sweep-runs", str(runs_of(sweep_path))]
    args += ["--rendered", str(rendered), "--out", str(tmp_path)]
    assert e1.main(args) == 2
    assert "error:" in capsys.readouterr().out
    assert not (tmp_path / "m08_e1.json").exists()


@pytest.mark.parametrize(
    "key, value, match",
    [
        ("max_side", 1024, "differ in max_side"),
        ("image_size_sent", [640, 827], "differ in image_size_sent"),
        ("bbox_mode", "norm1000", "differ in bbox_mode"),
    ],
)
def test_one_odd_page_in_a_run_is_refused(tmp_path, key, value, match):
    rendered = make_rendered(tmp_path / "rendered", [1])
    odd = page("packing_list", **{key: value})
    runs = write_run(tmp_path / "run", [1], pages={(1, "02_packing_list"): odd})
    with pytest.raises(E1Error, match=match):
        e1.backend_result(runs, rendered, [1])


def test_pages_must_match_the_run_config_max_side(tmp_path):
    rendered = make_rendered(tmp_path / "rendered", [1])
    runs = write_run(tmp_path / "run", [1], max_side=1024)
    config = json.loads((runs / "run_config.json").read_text())
    (runs / "run_config.json").write_text(json.dumps({**config, "max_side": 0}))
    with pytest.raises(E1Error, match="run_config has 0"):
        e1.backend_result(runs, rendered, [1])


def test_report_refuses_a_candidate_the_sweep_did_not_tune(test_split, tmp_path):
    rendered, base, cand, _ = test_split
    with pytest.raises(E1Error, match="not the one the sweep tuned"):
        report(base, cand, sweep_file(tmp_path, tuned_backend="other"), rendered)


def test_report_refuses_another_model_digest_than_the_tuned_run(test_split, tmp_path):
    rendered, base, cand, _ = test_split
    with pytest.raises(E1Error, match="differs from the sweep's tuned run"):
        report(base, cand, sweep_file(tmp_path, digest="zzz"), rendered)


def test_report_refuses_a_missing_tuned_run(test_split, tmp_path):
    rendered, base, cand, sweep_path = test_split
    shutil.rmtree(runs_of(sweep_path))
    with pytest.raises(E1Error, match="exactly one model digest"):
        report(base, cand, sweep_path, rendered)


def test_api_cost_is_computed_from_the_backend(test_split, tmp_path):
    assert api_cost_usd("ollama")[0] == "0"
    assert api_cost_usd("tesseract")[0] == "0"
    assert api_cost_usd("anthropic") == ("n/a", "no price table for this backend")
    rendered, base, cand, sweep_path = test_split
    r = report(base, cand, sweep_path, rendered)
    assert r["candidate"]["api_cost_usd"] == "0"
    assert r["candidate"]["api_cost_basis"] == "local backend, no API charge"
    md = e1.report_markdown(r)
    assert "baseline 0 (local backend, no API charge)" in md
    paid = {(1, stem): page(dt, backend="anthropic") for stem, dt in DOCS}
    rendered = make_rendered(tmp_path / "paid-rendered", [1])
    runs = write_run(tmp_path / "paid", [1], pages=paid)
    result, _, _ = e1.backend_result(runs, rendered, [1])
    assert result["api_cost_usd"] == "n/a"


def test_field_rows_need_every_printed_field(tmp_path):
    rendered = make_rendered(tmp_path / "rendered", [1])
    boxes = json.loads((rendered / "bundle_0001" / "boxes.json").read_text())
    del boxes["documents"]["packing_list"]["fields"]["quantity"]
    (rendered / "bundle_0001" / "boxes.json").write_text(json.dumps(boxes))
    runs = write_run(tmp_path / "run", [1], split="dev")
    with pytest.raises(E1Error, match="no printed quantity"):
        field_rows(runs, rendered, [1])


def test_e1_amount_comparison_is_frozen_on_the_legacy_parser():
    # M08 E1 results were scored with this lenient parse (ADR-029); the strict one rejects it
    from freight_exceptions.e1 import parse_money_e1_legacy
    from freight_exceptions.settlement import parse_money

    assert normalise("total_value_usd", "445 205.52") == "445205.52"
    assert parse_money_e1_legacy("445 205.52") == Decimal("445205.52")
    with pytest.raises(ValueError):
        parse_money("445 205.52")
