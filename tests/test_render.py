"""Rendering: determinism, counts, layouts, noise and ground-truth boxes on the right text."""

import json
from collections import Counter
from pathlib import Path

import pytest
from PIL import Image

from freight_exceptions.render import (
    LAYOUTS,
    NOISE_LEVELS,
    PAGE_SIZE,
    RENDERER_VERSION,
    Noise,
    main,
    manifest_hash,
    render_all,
    render_page,
)
from freight_exceptions.synth import generate

COMMITTED = Path(__file__).resolve().parent.parent / "data" / "rendered" / "v1.sha256"
DARK = 128


@pytest.fixture(scope="module")
def synth(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("synth") / "v1"
    generate(d, seed=42, count=200)
    return d


@pytest.fixture(scope="module")
def small(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("synth_small") / "v1"
    generate(d, seed=42, count=12)
    return d


@pytest.fixture(scope="module")
def rendered(synth, tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("rendered") / "v1"
    render_all(synth, d, seed=42)
    return d


def _docs(bundle: Path) -> dict[str, dict]:
    return {
        json.loads(p.read_text(encoding="utf-8"))["doc_type"]: json.loads(
            p.read_text(encoding="utf-8")
        )
        for p in sorted((bundle / "documents").glob("*.json"))
    }


def _boxes(bundle: Path) -> dict:
    return json.loads((bundle / "boxes.json").read_text(encoding="utf-8"))


def _files(d: Path) -> dict[str, bytes]:
    return {
        p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()
    }


def _a_doc(small: Path) -> dict:
    return _docs(small / "bundle_0001")["commercial_invoice"]


# --- determinism -----------------------------------------------------------------------


def test_same_seed_same_files_and_hash(small, tmp_path):
    h1 = render_all(small, tmp_path / "a", seed=42)
    h2 = render_all(small, tmp_path / "b", seed=42)
    assert h1 == h2
    assert _files(tmp_path / "a") == _files(tmp_path / "b")


def test_other_seed_other_hash(small, tmp_path):
    assert render_all(small, tmp_path / "a", seed=42) != render_all(small, tmp_path / "b", seed=7)


def test_hash_matches_committed(rendered):
    want = COMMITTED.read_text(encoding="utf-8").split()[0]
    assert manifest_hash(rendered) == want


def test_rerender_replaces_old_output(small, tmp_path):
    out = tmp_path / "r"
    h = render_all(small, out, seed=42)
    (out / "bundle_0001" / "stale.png").write_bytes(b"x")
    assert render_all(small, out, seed=42) == h
    assert not (out / "bundle_0001" / "stale.png").exists()


def test_refuses_foreign_folder(small, tmp_path):
    out = tmp_path / "r"
    out.mkdir()
    (out / "notes.txt").write_text("keep me", encoding="utf-8")
    with pytest.raises(ValueError, match="not a renderer folder"):
        render_all(small, out, seed=42)
    assert (out / "notes.txt").exists()


# --- counts, formats, variety ------------------------------------------------------------


def test_every_document_rendered_as_png_and_pdf(synth, rendered):
    bundles = sorted(rendered.glob("bundle_*"))
    assert len(bundles) == 200
    n_docs = sum(len(list((b / "documents").glob("*.json"))) for b in synth.glob("bundle_*"))
    pngs = list(rendered.glob("bundle_*/*.png"))
    pdfs = list(rendered.glob("bundle_*/*.pdf"))
    assert len(pngs) == len(pdfs) == n_docs
    assert n_docs >= 985  # 5 per bundle, minus bundles whose house B/L is missing


def test_png_size_and_pdf_one_page(rendered):
    b = rendered / "bundle_0001"
    for png in sorted(b.glob("*.png")):
        with Image.open(png) as im:
            assert im.size == PAGE_SIZE
        pdf = png.with_suffix(".pdf").read_bytes()
        assert pdf.startswith(b"%PDF-")
        assert b"/Count 1" in pdf
        assert b"CreationDate" not in pdf and b"ModDate" not in pdf


def test_layouts_and_noise_levels_all_used(rendered):
    layouts, levels = Counter(), Counter()
    for b in rendered.glob("bundle_*"):
        bx = _boxes(b)
        layouts[bx["layout"]] += 1
        for d in bx["documents"].values():
            levels[d["noise"]["level"]] += 1
    assert set(layouts) == set(LAYOUTS)
    assert min(layouts.values()) >= 50
    assert set(levels) == set(NOISE_LEVELS)
    assert min(levels.values()) >= 200


def test_heavy_noise_has_rotation_blur_and_stamp(rendered):
    heavy = [
        d["noise"]
        for b in rendered.glob("bundle_*")
        for d in _boxes(b)["documents"].values()
        if d["noise"]["level"] == "heavy"
    ]
    assert all(n["stamp"] is not None for n in heavy)
    assert all(n["blur"] != "0" for n in heavy)
    assert max(abs(float(n["angle_deg"])) for n in heavy) > 2


def test_no_floats_in_boxes(rendered):
    def has_float(o) -> bool:
        if isinstance(o, float):
            return True
        if isinstance(o, dict):
            return any(has_float(v) for v in o.values())
        if isinstance(o, list):
            return any(has_float(v) for v in o)
        return False

    assert not any(has_float(_boxes(b)) for b in rendered.glob("bundle_*"))


# --- box truth ---------------------------------------------------------------------------


def test_every_field_has_a_box_inside_the_page(synth, rendered):
    w, h = PAGE_SIZE
    for b in rendered.glob("bundle_*"):
        bx = _boxes(b)
        assert bx["renderer_version"] == RENDERER_VERSION
        assert bx["page_size"] == [w, h]
        docs = _docs(synth / b.name)
        assert set(bx["documents"]) == set(docs)
        for doc_type, d in docs.items():
            fields = bx["documents"][doc_type]["fields"]
            assert set(fields) == set(d["fields"])
            assert bx["documents"][doc_type]["doc_id"] == d["doc_id"]
            for name, f in fields.items():
                x0, y0, x1, y1 = f["bbox"]
                assert 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h, (b.name, doc_type, name)
                assert f["page"] == 1


def test_box_values_are_the_shown_values(synth, rendered):
    """Rendering never changes a value: injected errors and controls reach the page."""
    seen_injected = 0
    for b in rendered.glob("bundle_*"):
        bx = _boxes(b)
        for doc_type, d in _docs(synth / b.name).items():
            for name, f in d["fields"].items():
                assert bx["documents"][doc_type]["fields"][name]["value"] == str(f["value"])
        truth = json.loads((synth / b.name / "ground_truth.json").read_text(encoding="utf-8"))
        for inj in truth["injected"]:
            if inj["doc"] in bx["documents"] and inj["field"]:
                got = bx["documents"][inj["doc"]]["fields"][inj["field"]]["value"]
                assert got == str(inj["injected"])
                seen_injected += 1
    assert seen_injected >= 30


@pytest.mark.parametrize("layout", LAYOUTS)
def test_clean_box_contains_ink_and_ring_is_white(small, layout):
    doc = _a_doc(small)
    img, fields, _ = render_page(doc, layout, Noise.none())
    g = img.convert("L")
    for name, f in fields.items():
        x0, y0, x1, y1 = f["bbox"]
        inside = g.crop((x0, y0, x1, y1))
        assert inside.getextrema()[0] < DARK, name
        e = 4  # ink within 4 px of every edge: the box is tight, not merely around the text
        for strip in (
            (x0, y0, x0 + e, y1),
            (x1 - e, y0, x1, y1),
            (x0, y0, x1, y0 + e),
            (x0, y1 - e, x1, y1),
        ):
            assert g.crop(strip).getextrema()[0] < 200, (layout, name, strip)
        for ring in (
            (x0 - 6, y0 - 6, x1 + 6, y0),
            (x0 - 6, y1, x1 + 6, y1 + 6),
            (x0 - 6, y0, x0, y1),
            (x1, y0, x1 + 6, y1),
        ):
            assert g.crop(ring).getextrema()[0] >= 200, (layout, name, ring)


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("angle", ["-3", "2.5"])
def test_rotated_value_ink_lies_inside_boxes(small, layout, angle):
    """With labels, header and lines off, every dark pixel belongs to some value box."""
    doc = _a_doc(small)
    img, fields, _ = render_page(doc, layout, Noise(angle_deg=angle), chrome=False)
    g = img.convert("L")
    mask = Image.new("L", g.size, 0)
    for f in fields.values():
        x0, y0, x1, y1 = f["bbox"]
        mask.paste(255, (x0, y0, x1, y1))
        assert g.crop((x0, y0, x1, y1)).getextrema()[0] < DARK
    outside = Image.composite(Image.new("L", g.size, 255), g, mask)
    assert outside.getextrema()[0] >= DARK


def test_light_stamp_does_not_cover_a_value_box(rendered):
    for b in rendered.glob("bundle_*"):
        for d in _boxes(b)["documents"].values():
            n = d["noise"]
            if n["level"] != "light" or n["stamp"] is None:
                continue
            sx0, sy0, sx1, sy1 = n["stamp"]["bbox"]
            for f in d["fields"].values():
                x0, y0, x1, y1 = f["bbox"]
                assert x1 <= sx0 or sx1 <= x0 or y1 <= sy0 or sy1 <= y0


# --- CLI ---------------------------------------------------------------------------------


def test_cli_expect_and_overlay(small, tmp_path, capsys):
    out = tmp_path / "r"
    assert main(["--data", str(small), "--out", str(out), "--overlay", "2"]) == 0
    h = capsys.readouterr().out.split()[0]
    n_docs = sum(
        len(list((small / b / "documents").glob("*.json"))) for b in ("bundle_0001", "bundle_0002")
    )
    assert len(list((out / "_overlays").glob("*.png"))) == n_docs
    exp = tmp_path / "h.sha256"
    exp.write_text(h + "  x\n", encoding="utf-8")
    assert main(["--data", str(small), "--out", str(out), "--expect", str(exp)]) == 0
    assert "OK: matches" in capsys.readouterr().out
    exp.write_text("0" * 64 + "\n", encoding="utf-8")
    assert main(["--data", str(small), "--out", str(out), "--expect", str(exp)]) == 1
    assert "MISMATCH" in capsys.readouterr().out


def test_overlays_not_in_manifest(small, tmp_path):
    out = tmp_path / "r"
    main(["--data", str(small), "--out", str(out), "--overlay", "1"])
    manifest = (out / "MANIFEST.sha256").read_text(encoding="utf-8")
    assert "_overlays" not in manifest
    assert manifest_hash(out) == render_all(small, tmp_path / "s", seed=42)
