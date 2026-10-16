"""Extraction: schema, parsing, bbox mapping, the dev-split guard, and no ground truth sent."""

import builtins
import io
import json
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from freight_exceptions.extract import (
    FIELDS,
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
    strip_to_json,
)
from freight_exceptions.modelio import FakeBackend, RawPageResult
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
