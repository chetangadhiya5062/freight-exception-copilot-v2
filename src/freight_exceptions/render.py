"""Render synthetic bundle documents to PNG and PDF pages with ground-truth boxes.

Reads `bundle_*/documents/*.json` written by `synth.py` and draws each document's shown
values (injected errors and negative controls included) on one page in one of 3 layouts,
with seeded noise (rotation, blur, speckle, stamp). Each field's box is the ink extent of
its value, carried through the page rotation, in pixel coordinates of the final page.
"""

import argparse
import hashlib
import json
import math
import random
import shutil
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont

RENDERER_VERSION = "render-v1"
PAGE_SIZE = (1275, 1650)  # US letter at 150 dpi
DPI = 150.0
LAYOUTS = ("A", "B", "C")
NOISE_LEVELS = ("none", "light", "heavy")
NOISE_WEIGHTS = (3, 4, 3)
PAD = 2
STAMPS = ("RECEIVED", "COPY", "ORIGINAL", "CHECKED")
FOOTER = "SYNTHETIC DOCUMENT - INVENTED DATA FOR TESTING ONLY"

TITLES = {
    "commercial_invoice": "COMMERCIAL INVOICE",
    "packing_list": "PACKING LIST",
    "house_bl": "HOUSE BILL OF LADING",
    "entry_summary_draft": "ENTRY SUMMARY (DRAFT)",
    "arrival_notice": "ARRIVAL NOTICE",
}
LABELS = {
    "bl_number": "B/L Number",
    "consignee": "Consignee",
    "container_no": "Container No.",
    "country_of_origin": "Country of Origin",
    "description": "Description of Goods",
    "discharged_on": "Discharged On",
    "gross_weight_kg": "Gross Weight (kg)",
    "hts_code": "HTS Code",
    "net_weight_kg": "Net Weight (kg)",
    "port_of_discharge": "Port of Discharge",
    "quantity": "Quantity",
    "shipper": "Shipper",
    "total_value_usd": "Total Value (USD)",
}


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


@dataclass(frozen=True)
class Noise:
    level: str = "none"
    angle_deg: str = "0"
    blur: str = "0"
    speckle: int = 0
    stamp: bool = False

    @classmethod
    def none(cls) -> "Noise":
        return cls()

    @classmethod
    def draw(cls, rng: random.Random) -> "Noise":
        level = rng.choices(NOISE_LEVELS, weights=NOISE_WEIGHTS)[0]
        if level == "none":
            return cls()
        if level == "light":
            angle = Decimal(rng.randint(-100, 100)) / 100
            return cls(level, str(angle), "0.6", 400, rng.random() < 0.5)
        angle = Decimal(rng.randint(-300, 300)) / 100
        return cls(level, str(angle), "1.2", 3000, True)


def _slots(layout: str, n: int) -> list[tuple[tuple[int, int], tuple[int, int], Optional[tuple]]]:
    """(label xy, value xy, cell rectangle or None) for n fields."""
    out = []
    for k in range(n):
        if layout == "A":
            y = 240 + k * 80
            out.append(((90, y), (430, y), None))
        elif layout == "B":
            cx, cy = 80 + (k % 2) * 560, 230 + (k // 2) * 140
            out.append(((cx + 16, cy + 14), (cx + 16, cy + 56), (cx, cy, cx + 555, cy + 120)))
        else:
            y = 240 + k * 112
            out.append(((90, y), (90, y + 38), None))
    return out


def _ink_box(xy: tuple[int, int], text: str, font: ImageFont.FreeTypeFont) -> tuple[int, ...]:
    """Pixels actually inked by `text` drawn at xy (textbbox includes side bearings)."""
    x0, y0, x1, y1 = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox(xy, text, font=font)
    scratch = Image.new("L", (x1 - x0 + 4, y1 - y0 + 4), 0)
    ImageDraw.Draw(scratch).text((xy[0] - x0 + 2, xy[1] - y0 + 2), text, font=font, fill=255)
    ix0, iy0, ix1, iy1 = scratch.getbbox()
    return (x0 - 2 + ix0, y0 - 2 + iy0, x0 - 2 + ix1, y0 - 2 + iy1)


def _rotate_box(box: tuple[int, int, int, int], angle: float) -> list[int]:
    """Axis-aligned envelope of `box` after Image.rotate(angle) about the page centre."""
    w, h = PAGE_SIZE
    cx, cy = w / 2, h / 2
    t = math.radians(angle)
    c, s = math.cos(t), math.sin(t)
    x0, y0, x1, y1 = box
    xs, ys = [], []
    for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
        dx, dy = x - cx, y - cy
        xs.append(cx + dx * c + dy * s)
        ys.append(cy - dx * s + dy * c)
    grow = 0 if angle == 0 else 1
    return [
        max(0, math.floor(min(xs)) - grow),
        max(0, math.floor(min(ys)) - grow),
        min(w, math.ceil(max(xs)) + grow),
        min(h, math.ceil(max(ys)) + grow),
    ]


def _overlaps(a: list[int], b: list[int], margin: int = 0) -> bool:
    return not (
        a[2] + margin <= b[0]
        or b[2] + margin <= a[0]
        or a[3] + margin <= b[1]
        or b[3] + margin <= a[1]
    )


def _stamp(
    img: Image.Image, rng: random.Random, avoid: Optional[list[list[int]]]
) -> Optional[dict]:
    text = rng.choice(STAMPS)
    font = _font(56)
    tw, th = font.getbbox(text)[2:]
    layer = Image.new("RGBA", (tw + 40, th + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rectangle((2, 2, tw + 37, th + 37), outline=(200, 30, 30, 170), width=4)
    d.text((20, 14), text, font=font, fill=(200, 30, 30, 170))
    layer = layer.rotate(rng.randint(-15, 15), resample=Image.Resampling.BICUBIC, expand=True)
    w, h = PAGE_SIZE
    for _ in range(60):
        x = rng.randint(40, w - layer.width - 40)
        y = rng.randint(180, h - layer.height - 120)
        box = [x, y, x + layer.width, y + layer.height]
        if avoid is None or not any(_overlaps(box, f, margin=10) for f in avoid):
            img.alpha_composite(layer, (x, y))
            return {"text": text, "bbox": box}
    return None


def render_page(
    doc: dict,
    layout: str,
    noise: Noise,
    rng: Optional[random.Random] = None,
    chrome: bool = True,
) -> tuple[Image.Image, dict[str, dict], dict]:
    """Draw one document page. Returns (RGB image, field -> {value, page, bbox}, noise record).
    `chrome=False` leaves out title, labels, lines and footer (used to test the boxes)."""
    rng = rng or random.Random(0)
    img = Image.new("L", PAGE_SIZE, 255)
    d = ImageDraw.Draw(img)
    names = sorted(doc["fields"])
    if layout != "A":
        rng.shuffle(names)
    value_font = _font(28 if layout == "C" else 26)
    label_font = _font(20)
    if chrome:
        d.text((90, 70), TITLES[doc["doc_type"]], font=_font(42), fill=0)
        d.text((90, 132), f"Document No. {doc['doc_id']}", font=_font(22), fill=70)
        d.line((90, 180, PAGE_SIZE[0] - 90, 180), fill=90, width=3)
        d.text((90, PAGE_SIZE[1] - 90), FOOTER, font=_font(18), fill=110)

    raw: dict[str, tuple[str, tuple[int, int, int, int]]] = {}
    for name, (lxy, vxy, cell) in zip(names, _slots(layout, len(names)), strict=True):
        value = str(doc["fields"][name]["value"])
        if chrome:
            if cell:
                d.rectangle(cell, outline=120, width=2)
            d.text(lxy, LABELS.get(name, name), font=label_font, fill=90)
        d.text(vxy, value, font=value_font, fill=0)
        x0, y0, x1, y1 = _ink_box(vxy, value, value_font)
        raw[name] = (value, (x0 - PAD, y0 - PAD, x1 + PAD, y1 + PAD))

    angle = float(noise.angle_deg)
    if angle:
        img = img.rotate(
            angle,
            resample=Image.Resampling.BICUBIC,
            center=(PAGE_SIZE[0] / 2, PAGE_SIZE[1] / 2),
            fillcolor=255,
        )
    if noise.blur != "0":
        img = img.filter(ImageFilter.GaussianBlur(float(noise.blur)))
    if noise.speckle:
        px = img.load()
        for _ in range(noise.speckle):
            px[rng.randrange(PAGE_SIZE[0]), rng.randrange(PAGE_SIZE[1])] = rng.randint(0, 120)
    fields = {
        name: {"value": v, "page": 1, "bbox": _rotate_box(b, angle)}
        for name, (v, b) in sorted(raw.items())
    }
    img = img.convert("RGBA")
    stamp = None
    if noise.stamp:
        avoid = None if noise.level == "heavy" else [f["bbox"] for f in fields.values()]
        stamp = _stamp(img, rng, avoid)
    img = img.convert("RGB")
    record = {
        "level": noise.level,
        "angle_deg": noise.angle_deg,
        "blur": noise.blur,
        "speckle": noise.speckle,
        "stamp": stamp,
    }
    return img, fields, record


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_hash(out: str | Path) -> str:
    return _sha((Path(out) / "MANIFEST.sha256").read_bytes())


def _dump(path: Path, obj: Any) -> None:
    text = json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
    path.write_bytes(text.encode("utf-8"))


def _render_bundle(src: Path, dst: Path, seed: int, data_hash: str) -> None:
    rng = random.Random(f"{seed}:render:{src.name}")
    layout = LAYOUTS[rng.randrange(len(LAYOUTS))]
    dst.mkdir(parents=True)
    documents = {}
    for p in sorted((src / "documents").glob("*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        noise = Noise.draw(rng)
        img, fields, record = render_page(doc, layout, noise, rng)
        img.save(dst / f"{p.stem}.png", "PNG", dpi=(DPI, DPI))
        img.save(dst / f"{p.stem}.pdf", "PDF", resolution=DPI, creationDate=None, modDate=None)
        documents[doc["doc_type"]] = {
            "doc_id": doc["doc_id"],
            "png": f"{p.stem}.png",
            "pdf": f"{p.stem}.pdf",
            "noise": record,
            "fields": fields,
        }
    _dump(
        dst / "boxes.json",
        {
            "bundle_id": src.name,
            "seed": seed,
            "renderer_version": RENDERER_VERSION,
            "synthetic_data_hash": data_hash,
            "layout": layout,
            "page_size": list(PAGE_SIZE),
            "bbox_units": "pixels, origin top-left, [x0, y0, x1, y1]",
            "documents": documents,
        },
    )


def render_all(data: str | Path, out: str | Path, seed: int = 42) -> str:
    """Render every bundle in `data` to `out` (replacing earlier renderer output) and return
    the rendered-set hash. A folder holding anything else is refused, never deleted."""
    data, out = Path(data), Path(out)
    if out.exists():
        foreign = [
            p.name
            for p in out.iterdir()
            if not (
                p.name == "MANIFEST.sha256"
                or (p.is_dir() and (p.name.startswith("bundle_") or p.name == "_overlays"))
            )
        ]
        if foreign:
            raise ValueError(f"{out} is not a renderer folder (contains {sorted(foreign)})")
        for p in out.iterdir():
            if p.is_dir():
                shutil.rmtree(p)
    out.mkdir(parents=True, exist_ok=True)
    data_hash = _sha((data / "MANIFEST.sha256").read_bytes())
    for src in sorted(data.glob("bundle_*")):
        _render_bundle(src, out / src.name, seed, data_hash)

    lines = [
        f"{_sha(p.read_bytes())}  {p.relative_to(out).as_posix()}\n"
        for p in sorted(out.rglob("*"), key=lambda p: p.relative_to(out).as_posix())
        if p.is_file() and p.name != "MANIFEST.sha256" and "_overlays" not in p.parts
    ]
    (out / "MANIFEST.sha256").write_bytes("".join(lines).encode("utf-8"))
    return manifest_hash(out)


def write_overlays(out: str | Path, n: int) -> list[Path]:
    """Draw the truth boxes on the first n bundles' pages, for checking by eye."""
    out = Path(out)
    dest = out / "_overlays"
    dest.mkdir(exist_ok=True)
    written = []
    for b in sorted(out.glob("bundle_*"))[:n]:
        boxes = json.loads((b / "boxes.json").read_text(encoding="utf-8"))
        for doc in boxes["documents"].values():
            with Image.open(b / doc["png"]) as im:
                img = im.convert("RGB")
            d = ImageDraw.Draw(img)
            for name, f in doc["fields"].items():
                d.rectangle(f["bbox"], outline=(0, 170, 0), width=2)
                d.text((f["bbox"][0], f["bbox"][1] - 16), name, font=_font(14), fill=(0, 0, 220))
            if doc["noise"]["stamp"]:
                d.rectangle(doc["noise"]["stamp"]["bbox"], outline=(220, 0, 220), width=2)
            path = dest / f"{b.name}_{doc['png']}"
            img.save(path, "PNG")
            written.append(path)
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Render synthetic bundles to PNG and PDF")
    ap.add_argument("--data", default="data/synthetic/v1")
    ap.add_argument("--out", default="data/rendered/v1")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--overlay", type=int, default=0, help="write box overlays for N bundles")
    ap.add_argument("--expect", default=None, help="file whose first word is the expected hash")
    args = ap.parse_args(argv)
    h = render_all(args.data, args.out, args.seed)
    n = len(list(Path(args.out).glob("bundle_*")))
    print(f"{h}  {args.out} (seed={args.seed}, bundles={n}, {RENDERER_VERSION})")
    if args.overlay:
        written = write_overlays(args.out, args.overlay)
        print(f"wrote {len(written)} overlays to {Path(args.out) / '_overlays'}")
    if args.expect:
        want = Path(args.expect).read_text(encoding="utf-8").split()[0]
        if h != want:
            print(f"MISMATCH: expected {want}")
            return 1
        print("OK: matches " + args.expect)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
