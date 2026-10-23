"""Extraction: schema, parsing, bbox mapping, the dev-split guard, and no ground truth sent."""

import builtins
import io
import json
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from freight_exceptions import extract
from freight_exceptions.extract import (
    FIELDS,
    ConfigMismatch,
    json_schema,
    load_prompt,
    main,
    map_bbox,
    page_model,
    parse_bundles,
    parse_money,
    postprocess,
    render_prompt,
    run,
    sent_size,
    strip_to_json,
)
from freight_exceptions.modelio import BackendUnavailable, FakeBackend, RawPageResult
from freight_exceptions.models import Document
from freight_exceptions.synth import generate

SECRET_CONSIGNEE = "Secret Truth Importer 999 LLC"


def answer(doc_type, **overrides):
    fields = {
        name: {"value": f"v-{name}", "bbox": [100, 200, 300, 220], "confidence": "0.9"}
        for name in FIELDS[doc_type]
    }
    fields.update(overrides)
    return json.dumps({"fields": fields})


def raw(text, **kw):
    base = dict(backend="fake", model="m", model_digest="d", seconds="1.000")
    return RawPageResult(text=text, **{**base, **kw})


def test_fields_match_ground_truth_names(tmp_path):
    generate(tmp_path / "v1", seed=42, count=100)
    seen: dict[str, set] = {}
    for gt in (tmp_path / "v1").glob("bundle_*/ground_truth.json"):
        for doc, fields in json.loads(gt.read_text())["fields"].items():
            seen.setdefault(doc, set()).update(fields)
    assert {doc: set(f) for doc, f in FIELDS.items()} == seen


def test_schema_rejects_numbers_and_extra_keys():
    model = page_model("packing_list")
    model.model_validate_json(answer("packing_list"))
    with pytest.raises(ValidationError):
        model.model_validate_json(
            answer("packing_list", quantity={"value": 48, "bbox": None, "confidence": "0.9"})
        )
    with pytest.raises(ValidationError):
        model.model_validate_json(
            answer("packing_list", quantity={"value": "48", "bbox": None, "confidence": 0.9})
        )
    with pytest.raises(ValidationError):
        model.model_validate_json(
            answer("packing_list", extra={"value": "x", "bbox": None, "confidence": "1"})
        )
    with pytest.raises(ValidationError):
        model.model_validate_json(
            answer("packing_list", quantity={"value": "48", "bbox": [1, 2, 3], "confidence": "1"})
        )


def test_schema_for_constrained_decoding_has_no_refs():
    text = json.dumps(json_schema("house_bl"))
    assert "$ref" not in text and "$defs" not in text
    assert set(json_schema("house_bl")["properties"]["fields"]["required"]) == set(
        FIELDS["house_bl"]
    )


def test_prompt_is_versioned_and_filled():
    template, sha = load_prompt()
    assert len(sha) == 64
    text = render_prompt(template, "packing_list")
    assert "{" + "doc_type}" not in text and "packing_list" in text
    assert "net_weight_kg" in text


def test_thinking_text_is_stripped():
    body = answer("packing_list")
    assert strip_to_json(body) == (body, False)
    assert strip_to_json(f"<think>let me see {{x}}</think>\n{body}") == (body, True)
    assert strip_to_json(f"Thinking... done.\n{body}\nHope that helps") == (body, True)
    out = postprocess(
        raw(f"Okay, the page shows\n{body}"), "packing_list", "untrusted", (1275, 1650)
    )
    assert out["valid"] and out["thinking_stripped"]


@pytest.mark.parametrize(
    "text, expected",
    [("397256.64", "397256.64"), ("$397,256.64", "397256.64"), ("USD 1,000.00", "1000.00")],
)
def test_parse_money(text, expected):
    assert parse_money(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["about 400k", "", "NaN", "1.2.3"])
def test_bad_money_raises(text):
    with pytest.raises(ValueError):
        parse_money(text)


@pytest.mark.parametrize(
    "text", ["1,2,3", "12.000,50", "12,34", "1E+3", "5 0", "$$5", "1.", "-5", "12.345"]
)
def test_malformed_money_is_rejected(text):
    with pytest.raises(ValueError):
        parse_money(text)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1,840", "1840"),
        ("$ 150,000.00", "150000.00"),
        ("US$1,000,000.5", "1000000.5"),
        ("0.05", "0.05"),
    ],
)
def test_grouped_money_is_accepted(text, expected):
    assert parse_money(text) == Decimal(expected)


def test_money_is_decimal_and_bad_money_is_marked_not_dropped():
    good = postprocess(
        raw(
            answer(
                "entry_summary_draft",
                total_value_usd={"value": "$1,250.50", "bbox": None, "confidence": "0.8"},
            )
        ),
        "entry_summary_draft",
        "untrusted",
        (1275, 1650),
    )
    assert good["fields"]["total_value_usd"]["value_decimal"] == "1250.50"
    assert good["fields"]["total_value_usd"]["value"] == "$1,250.50"
    bad = postprocess(
        raw(
            answer(
                "entry_summary_draft",
                total_value_usd={"value": "unclear", "bbox": None, "confidence": "0.2"},
            )
        ),
        "entry_summary_draft",
        "untrusted",
        (1275, 1650),
    )
    assert bad["valid"]
    assert "not a money amount" in bad["fields"]["total_value_usd"]["invalid"]


def test_out_of_range_confidence_is_marked():
    out = postprocess(
        raw(answer("packing_list", quantity={"value": "48", "bbox": None, "confidence": "high"})),
        "packing_list",
        "untrusted",
        (1275, 1650),
    )
    assert out["fields"]["quantity"]["confidence"] == "0"
    assert "confidence" in out["fields"]["quantity"]["invalid"]


def test_bbox_mapping():
    assert map_bbox([10, 20, 30, 40], "pixels", (1275, 1650)) == [10, 20, 30, 40]
    assert map_bbox([100, 200, 500, 1000], "norm1000", (1275, 1650)) == [128, 330, 638, 1650]
    assert map_bbox([1, 2, 3, 4], "untrusted", (1275, 1650)) is None
    # pixel boxes from a downscaled image: 100*1275/791 = 161.19, 200*1650/1024 = 322.27,
    # 300*1275/791 = 483.57, 220*1650/1024 = 354.49
    page, sent = (1275, 1650), (791, 1024)
    assert map_bbox([100, 200, 300, 220], "pixels", page, sent) == [161, 322, 484, 354]
    assert map_bbox([100, 200, 300, 220], "pixels", page, page) == [100, 200, 300, 220]
    assert map_bbox([100, 200, 500, 1000], "norm1000", page, sent) == [128, 330, 638, 1650]


@pytest.mark.parametrize(
    "size, max_side, expected",
    [
        ((1275, 1650), 0, (1275, 1650)),
        ((1275, 1650), 2000, (1275, 1650)),
        ((1275, 1650), 1650, (1275, 1650)),
        ((1275, 1650), 1024, (791, 1024)),  # 1275*1024/1650 = 791.27
        ((1275, 1650), 768, (593, 768)),  # 1275*768/1650 = 593.45
        ((1650, 1275), 1280, (1280, 989)),  # 1275*1280/1650 = 989.09
    ],
)
def test_sent_size(size, max_side, expected):
    assert sent_size(size, max_side) == expected


def test_untrusted_boxes_are_kept_raw_but_not_used_as_evidence():
    out = postprocess(raw(answer("packing_list")), "packing_list", "untrusted", (1275, 1650))
    f = out["fields"]["quantity"]
    assert f["bbox_raw"] == [100, 200, 300, 220] and "bbox" not in f
    assert out["bbox_trusted"] is False


def test_backend_box_units_override_the_mode():
    out = postprocess(
        raw(answer("packing_list"), bbox_units="pixels"), "packing_list", "untrusted", (1275, 1650)
    )
    assert out["fields"]["quantity"]["bbox"] == [100, 200, 300, 220]
    assert out["bbox_trusted"] is True


def test_schema_failure_keeps_raw_text_and_error():
    out = postprocess(
        raw('{"fields": {"quantity": 48}}'), "packing_list", "untrusted", (1275, 1650)
    )
    assert not out["valid"]
    assert out["error"].startswith("schema:")
    assert out["raw_text"] == '{"fields": {"quantity": 48}}'


def test_backend_error_is_recorded():
    out = postprocess(raw("", error="timed out after 30s"), "packing_list", "untrusted", (1, 1))
    assert out == {
        "valid": False,
        "thinking_stripped": False,
        "fields": {},
        "error": "timed out after 30s",
    }


def test_bundles_above_100_are_refused():
    assert parse_bundles("1-5") == [1, 2, 3, 4, 5]
    assert parse_bundles("3,1,2-3") == [1, 2, 3]
    with pytest.raises(ValueError, match="held-out"):
        parse_bundles("99-101")
    with pytest.raises(ValueError):
        parse_bundles("0-2")


def test_cli_refuses_held_out_bundles(tmp_path, capsys):
    assert main(["--bundles", "101", "--out", str(tmp_path)]) == 2
    assert "held-out" in capsys.readouterr().out


def test_test_split_allows_only_101_to_200():
    assert parse_bundles("101-200", "test") == list(range(101, 201))
    for spec in ("100-101", "5", "201", "150-201"):
        with pytest.raises(ValueError, match="test split"):
            parse_bundles(spec, "test")
    with pytest.raises(ValueError, match="split must be"):
        parse_bundles("1", "train")


def test_cli_test_split_refuses_dev_bundles(tmp_path, capsys):
    assert main(["--split", "test", "--bundles", "5", "--out", str(tmp_path)]) == 2
    assert "test split" in capsys.readouterr().out
    assert main(["--max-side", "-1", "--bundles", "5", "--out", str(tmp_path)]) == 2


@pytest.fixture
def rendered(tmp_path) -> Path:
    """One bundle with two blank pages plus scoring files holding a secret value."""
    folder = tmp_path / "rendered" / "bundle_0001"
    folder.mkdir(parents=True)
    for name in ("01_commercial_invoice", "02_packing_list"):
        Image.new("RGB", (1275, 1650), "white").save(folder / f"{name}.png")
    secret = {"value": SECRET_CONSIGNEE, "bbox": [1, 2, 3, 4], "page": 1}
    (folder / "boxes.json").write_text(json.dumps({"documents": {"x": {"fields": {"c": secret}}}}))
    (folder / "ground_truth.json").write_text(json.dumps({"fields": {"c": SECRET_CONSIGNEE}}))
    return tmp_path / "rendered"


def test_run_writes_valid_pages_that_load_as_documents(rendered, tmp_path):
    backend = FakeBackend(responses=lambda req: answer(req.doc_type))
    summary = run(rendered, [1], tmp_path / "out", backend, "norm1000")
    assert (summary["pages"], summary["pages_valid"], summary["pages_error"]) == (2, 2, 0)
    page = json.loads((tmp_path / "out" / "bundle_0001" / "02_packing_list.json").read_text())
    for key in ("backend", "model", "model_digest", "prompt_version", "prompt_sha256", "seconds"):
        assert page[key]
    assert page["extractor"] == "fake:fake-model@extract_page/v1"
    doc = Document.from_json(page)
    assert doc.get("quantity").value == "v-quantity"
    assert doc.get("quantity").evidence.bbox == (128, 330, 383, 363)
    assert json.loads((tmp_path / "out" / "run.json").read_text())["pages_valid"] == 2


def test_failed_pages_are_written_and_counted(rendered, tmp_path):
    backend = FakeBackend(responses=lambda req: "", error="timed out after 30s")
    summary = run(rendered, [1], tmp_path / "out", backend, "untrusted")
    assert summary["pages_error"] == 2
    assert len(backend.requests) == 2  # one call per page, no retries


def test_ground_truth_and_boxes_are_never_read_or_sent(rendered, tmp_path, monkeypatch):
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
    backend = FakeBackend(responses=lambda req: answer(req.doc_type))
    run(rendered, [1], tmp_path / "out", backend, "untrusted")
    monkeypatch.undo()
    assert any(p.endswith(".png") for p in opened)
    assert not [p for p in opened if Path(p).name in ("ground_truth.json", "boxes.json")]
    for req in backend.requests:
        assert SECRET_CONSIGNEE not in req.prompt_text
        assert SECRET_CONSIGNEE.encode() not in req.image_png
        assert set(vars(req)) == {
            "image_png",
            "doc_type",
            "fields",
            "prompt_text",
            "prompt_version",
            "json_schema",
        }


def test_downscaled_page_is_sent_and_boxes_map_back(rendered, tmp_path):
    sizes = []

    def respond(req):
        with Image.open(io.BytesIO(req.image_png)) as im:
            sizes.append(im.size)
        return answer(req.doc_type)

    backend = FakeBackend(responses=respond, bbox_units="pixels")
    summary = run(rendered, [1], tmp_path / "out", backend, "untrusted", max_side=1024)
    assert sizes == [(791, 1024), (791, 1024)]
    assert summary["max_side"] == 1024
    page = json.loads((tmp_path / "out" / "bundle_0001" / "02_packing_list.json").read_text())
    assert (page["page_size"], page["image_size_sent"], page["max_side"]) == (
        [1275, 1650],
        [791, 1024],
        1024,
    )
    assert page["fields"]["quantity"]["bbox_raw"] == [100, 200, 300, 220]
    assert page["fields"]["quantity"]["bbox"] == [161, 322, 484, 354]


def test_resume_skips_written_pages_without_calling_the_backend(rendered, tmp_path):
    out = tmp_path / "out"
    run(rendered, [1], out, FakeBackend(responses=lambda req: answer(req.doc_type)), "norm1000")
    first = (out / "bundle_0001" / "01_commercial_invoice.json").read_bytes()
    again = FakeBackend(responses=lambda req: answer(req.doc_type))
    summary = run(rendered, [1], out, again, "norm1000", resume=True)
    assert again.requests == [] and summary["pages"] == 2
    assert (out / "bundle_0001" / "01_commercial_invoice.json").read_bytes() == first
    (out / "bundle_0001" / "02_packing_list.json").unlink()
    third = FakeBackend(responses=lambda req: answer(req.doc_type))
    run(rendered, [1], out, third, "norm1000", resume=True)
    assert [r.doc_type for r in third.requests] == ["packing_list"]


def test_resume_does_not_retry_error_pages(rendered, tmp_path):
    out = tmp_path / "out"
    run(rendered, [1], out, FakeBackend(responses=lambda r: "", error="timed out"), "norm1000")
    again = FakeBackend(responses=lambda req: answer(req.doc_type))
    summary = run(rendered, [1], out, again, "norm1000", resume=True)
    assert again.requests == [] and summary["pages_error"] == 2


def test_resume_refuses_another_configuration(rendered, tmp_path):
    out = tmp_path / "out"
    run(rendered, [1], out, FakeBackend(responses=lambda req: answer(req.doc_type)), "norm1000")
    other = FakeBackend(responses=lambda req: answer(req.doc_type))
    with pytest.raises(ConfigMismatch, match="max_side"):
        run(rendered, [1], out, other, "norm1000", max_side=1024, resume=True)
    with pytest.raises(ConfigMismatch, match="bbox_mode"):
        run(rendered, [1], out, other, "pixels", resume=True)
    assert other.requests == []


def stopping_backend(after: int) -> FakeBackend:
    calls = []

    def respond(req):
        calls.append(req.doc_type)
        if len(calls) > after:
            raise KeyboardInterrupt
        return answer(req.doc_type)

    return FakeBackend(responses=respond)


def test_ctrl_c_keeps_written_pages_and_resumes(rendered, tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    monkeypatch.setenv("BBOX_MODE", "norm1000")
    monkeypatch.setattr(extract, "get_backend", lambda env: stopping_backend(after=1))
    args = ["--rendered", str(rendered), "--bundles", "1", "--out", str(out), "--resume"]
    assert main(args) == 130
    assert "1 pages written" in capsys.readouterr().out
    assert [p.name for p in (out / "bundle_0001").iterdir()] == ["01_commercial_invoice.json"]
    resumed = FakeBackend(responses=lambda req: answer(req.doc_type))
    monkeypatch.setattr(extract, "get_backend", lambda env: resumed)
    assert main(args) == 0
    assert [r.doc_type for r in resumed.requests] == ["packing_list"]
    assert json.loads((out / "run.json").read_text())["pages_valid"] == 2


def test_interrupted_write_leaves_no_page_file(rendered, tmp_path, monkeypatch):
    out = tmp_path / "out"
    real_replace = extract.os.replace
    calls = []

    def replace(src, dst):
        calls.append(dst)
        if len(calls) == 2:  # 1st is run_config.json, 2nd the first page
            raise KeyboardInterrupt
        real_replace(src, dst)

    monkeypatch.setattr(extract.os, "replace", replace)
    with pytest.raises(KeyboardInterrupt):
        run(rendered, [1], out, FakeBackend(responses=lambda r: answer(r.doc_type)), "norm1000")
    monkeypatch.undo()
    assert not (out / "bundle_0001" / "01_commercial_invoice.json").exists()
    again = FakeBackend(responses=lambda req: answer(req.doc_type))
    run(rendered, [1], out, again, "norm1000", resume=True)
    assert len(again.requests) == 2


def going_down_backend(after: int) -> FakeBackend:
    calls = []

    def respond(req):
        calls.append(req.doc_type)
        if len(calls) > after:
            raise BackendUnavailable("connection failed: [Errno 111] Connection refused")
        return answer(req.doc_type)

    return FakeBackend(responses=respond)


def test_backend_going_down_aborts_the_run_and_resume_continues(rendered, tmp_path):
    out = tmp_path / "out"
    with pytest.raises(BackendUnavailable, match="nothing written for bundle_0001/02_packing_list"):
        run(rendered, [1], out, going_down_backend(after=1), "norm1000")
    assert [p.name for p in (out / "bundle_0001").iterdir()] == ["01_commercial_invoice.json"]
    assert not (out / "run.json").exists()
    healthy = FakeBackend(responses=lambda req: answer(req.doc_type))
    summary = run(rendered, [1], out, healthy, "norm1000", resume=True)
    assert [r.doc_type for r in healthy.requests] == ["packing_list"]
    assert (summary["pages"], summary["pages_valid"], summary["pages_error"]) == (2, 2, 0)


def test_cli_exits_3_when_the_backend_is_down(rendered, tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    monkeypatch.setenv("BBOX_MODE", "norm1000")
    monkeypatch.setattr(extract, "get_backend", lambda env: going_down_backend(after=0))
    args = ["--rendered", str(rendered), "--bundles", "1", "--out", str(out)]
    assert main(args) == 3
    message = capsys.readouterr().out
    assert "backend unavailable" in message and "run the same command to resume" in message
    assert not list(out.glob("bundle_*/*.json"))


def test_timeouts_and_cut_output_stay_counted_page_errors(rendered, tmp_path):
    backend = FakeBackend(responses=lambda r: "", error="output cut at 2048 tokens")
    summary = run(rendered, [1], tmp_path / "out", backend, "norm1000")
    assert summary["pages_error"] == 2


def test_run_config_records_backend_settings(rendered, tmp_path):
    out = tmp_path / "out"
    run(rendered, [1], out, FakeBackend(responses=lambda r: answer(r.doc_type)), "norm1000")
    assert json.loads((out / "run_config.json").read_text())["backend_config"] == {
        "model": "fake-model"
    }


def test_resume_refuses_changed_backend_settings(rendered, tmp_path):
    out = tmp_path / "out"
    run(rendered, [1], out, FakeBackend(responses=lambda r: answer(r.doc_type)), "norm1000")
    other = FakeBackend(responses=lambda r: answer(r.doc_type), model="another-model")
    with pytest.raises(ConfigMismatch, match="backend_config"):
        run(rendered, [1], out, other, "norm1000", resume=True)


def snapshot(out: Path) -> dict[str, bytes]:
    return {str(p.relative_to(out)): p.read_bytes() for p in sorted(out.rglob("*.json"))}


def test_rerun_without_flags_refuses_and_deletes_nothing(rendered, tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    run(rendered, [1], out, FakeBackend(responses=lambda r: answer(r.doc_type)), "norm1000")
    before = snapshot(out)
    again = FakeBackend(responses=lambda r: answer(r.doc_type))
    with pytest.raises(extract.OutNotEmpty, match="use --resume to continue or --fresh"):
        run(rendered, [1], out, again, "norm1000")
    assert again.requests == [] and snapshot(out) == before
    monkeypatch.setenv("BBOX_MODE", "norm1000")
    monkeypatch.setattr(extract, "get_backend", lambda env: again)
    assert main(["--rendered", str(rendered), "--bundles", "1", "--out", str(out)]) == 2
    assert (
        f"error: {out} already has pages; use --resume to continue or --fresh to delete them "
        "and start over"
    ) in capsys.readouterr().out
    assert snapshot(out) == before


def test_fresh_deletes_old_pages_and_counts_them(rendered, tmp_path, capsys):
    out = tmp_path / "out"
    stale = rendered / "bundle_0002"
    stale.mkdir()
    Image.new("RGB", (1275, 1650), "white").save(stale / "01_commercial_invoice.png")
    run(rendered, [1, 2], out, FakeBackend(responses=lambda r: answer(r.doc_type)), "norm1000")
    assert (out / "bundle_0002" / "01_commercial_invoice.json").exists()
    capsys.readouterr()
    run(
        rendered,
        [1],
        out,
        FakeBackend(responses=lambda r: answer(r.doc_type)),
        "norm1000",
        fresh=True,
    )
    assert "fresh: deleted 4 files in" in capsys.readouterr().out
    assert not list((out / "bundle_0002").glob("*.json"))
    assert sorted(p.name for p in out.glob("bundle_*/*.json")) == [
        "01_commercial_invoice.json",
        "02_packing_list.json",
    ]
    assert json.loads((out / "run.json").read_text())["pages"] == 2


def test_fresh_and_resume_exclude_each_other(rendered, tmp_path):
    with pytest.raises(SystemExit):
        main(
            [
                "--rendered",
                str(rendered),
                "--bundles",
                "1",
                "--out",
                str(tmp_path),
                "--fresh",
                "--resume",
            ]
        )


def test_cli_refuses_config_mismatch(rendered, tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    monkeypatch.setenv("BBOX_MODE", "norm1000")
    monkeypatch.setattr(
        extract, "get_backend", lambda env: FakeBackend(responses=lambda r: answer(r.doc_type))
    )
    base = ["--rendered", str(rendered), "--bundles", "1", "--out", str(out), "--resume"]
    assert main(base) == 0
    assert main(base + ["--max-side", "768"]) == 2
    assert "another configuration" in capsys.readouterr().out
