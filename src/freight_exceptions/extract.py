"""Field extraction from rendered pages (M08.1, ADR-017).

    uv run --env-file .env python -m freight_exceptions.extract \\
        --rendered data/rendered/v1 --bundles 1-5 --out data/extracted/trial

Reads only the page PNGs. ground_truth.json and boxes.json are never opened here; they are
for scoring. Each page goes through the one model interface (`modelio.get_backend`), the
answer is validated against a per-document schema (all values strings), money is parsed to
Decimal, and every page records backend, model, digest, prompt version and seconds. A page
that fails is written with its error and raw text; nothing is retried. Bundles above 100 are
the held-out report split and are refused unless `--split test` is given, which allows only
101-200 (ADR-016, ADR-018).

`--max-side N` downscales each page so its long side is N px before it is sent (0 = full
size); boxes are mapped back to page pixels. `--resume` skips pages already written (page
files are written atomically, so an existing file is complete; error pages are not retried)
and refuses an output folder written with another configuration. Ctrl+C keeps every page
written so far; the same command resumes."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional

from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    ValidationError,
    create_model,
)

from .modelio import Backend, BackendUnavailable, PageRequest, RawPageResult, get_backend
from .settings import SettingsError

PROMPTS = Path(__file__).resolve().parent.parent.parent / "prompts"
PROMPT_NAME = "extract_page/v1"
DEV_MAX_BUNDLE = 100
TEST_MAX_BUNDLE = 200
SPLITS = ("dev", "test")
BBOX_MODES = ("pixels", "norm1000", "untrusted")
MONEY_FIELDS = ("total_value_usd",)

# Field names per document type; they match ground_truth.json (tests/test_extract.py).
FIELDS: dict[str, tuple[str, ...]] = {
    "arrival_notice": (
        "bl_number",
        "consignee",
        "container_no",
        "discharged_on",
        "port_of_discharge",
    ),
    "commercial_invoice": (
        "consignee",
        "container_no",
        "country_of_origin",
        "gross_weight_kg",
        "hts_code",
        "quantity",
        "total_value_usd",
    ),
    "entry_summary_draft": (
        "consignee",
        "container_no",
        "country_of_origin",
        "hts_code",
        "total_value_usd",
    ),
    "house_bl": ("consignee", "container_no", "country_of_origin", "gross_weight_kg", "quantity"),
    "packing_list": ("container_no", "gross_weight_kg", "net_weight_kg", "quantity"),
}


class FieldOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Optional[StrictStr]
    bbox: Optional[list[StrictInt]] = Field(min_length=4, max_length=4)
    confidence: StrictStr


def page_model(doc_type: str) -> type[BaseModel]:
    fields = create_model(
        f"{doc_type}_fields",
        __config__=ConfigDict(extra="forbid"),
        **{name: (FieldOut, ...) for name in FIELDS[doc_type]},
    )
    return create_model(
        f"{doc_type}_page", __config__=ConfigDict(extra="forbid"), fields=(fields, ...)
    )


def _inline(node: Any, defs: dict) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline(defs[node["$ref"].rsplit("/", 1)[-1]], defs)
        return {k: _inline(v, defs) for k, v in node.items() if k not in ("$defs", "title")}
    if isinstance(node, list):
        return [_inline(v, defs) for v in node]
    return node


def json_schema(doc_type: str) -> dict:
    """JSON schema of a page answer with $refs inlined (constrained decoders handle it best)."""
    schema = page_model(doc_type).model_json_schema()
    return _inline(schema, schema.get("$defs", {}))


# ---------------------------------------------------------------- prompt


def load_prompt(name: str = PROMPT_NAME) -> tuple[str, str]:
    """(template, sha256) of prompts/<name>.md."""
    data = (PROMPTS / f"{name}.md").read_bytes()
    return data.decode("utf-8"), hashlib.sha256(data).hexdigest()


def render_prompt(template: str, doc_type: str) -> str:
    return (
        template.replace("{doc_type}", doc_type)
        .replace("{fields}", ", ".join(FIELDS[doc_type]))
        .replace("{schema}", json.dumps(json_schema(doc_type), sort_keys=True))
    )


# ---------------------------------------------------------------- parsing


def strip_to_json(text: str) -> tuple[str, bool]:
    """The outermost {...} of a model answer, and whether anything else had to be removed."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        return text, False
    core = cleaned[start : end + 1]
    return core, core != text.strip()


def parse_money(text: str) -> Decimal:
    cleaned = re.sub(r"(?i)\bUSD\b|US\$|\$|,|\s", "", text)
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"not a money amount: {text!r}") from None
    if not value.is_finite():
        raise ValueError(f"not a money amount: {text!r}")
    return value


def map_bbox(
    raw: list[int], mode: str, size: tuple[int, int], sent: Optional[tuple[int, int]] = None
) -> Optional[list[int]]:
    """Model box -> page pixels [x0, y0, x1, y1]; None while the mode is untrusted.

    `sent` is the size of the image the backend saw; pixel boxes are scaled from it."""
    if mode == "pixels":
        if sent is None or tuple(sent) == tuple(size):
            return list(raw)
        scale = (size[0], size[1], size[0], size[1])
        den = (sent[0], sent[1], sent[0], sent[1])
        return [
            int((Decimal(v) * s / d).quantize(Decimal(1), ROUND_HALF_UP))
            for v, s, d in zip(raw, scale, den, strict=True)
        ]
    if mode == "norm1000":
        w, h = size
        scale = (w, h, w, h)
        return [
            int((Decimal(v) * s / 1000).quantize(Decimal(1), ROUND_HALF_UP))
            for v, s in zip(raw, scale, strict=True)
        ]
    if mode == "untrusted":
        return None
    raise SettingsError(f"BBOX_MODE must be one of {BBOX_MODES}, got {mode!r}")


def _confidence(text: str) -> Optional[Decimal]:
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if Decimal(0) <= value <= Decimal(1) else None


def postprocess(
    raw: RawPageResult,
    doc_type: str,
    bbox_mode: str,
    size: tuple[int, int],
    sent: Optional[tuple[int, int]] = None,
) -> dict[str, Any]:
    """Validated fields (or an error) for one page, in Document.from_json shape."""
    out: dict[str, Any] = {"valid": False, "thinking_stripped": False, "fields": {}}
    if raw.error:
        out["error"] = raw.error
        return out
    core, stripped = strip_to_json(raw.text)
    out["thinking_stripped"] = stripped
    try:
        page = page_model(doc_type).model_validate_json(core)
    except ValidationError as e:
        out["error"] = f"schema: {e.error_count()} errors: {e.errors()[0]['msg']}"
        out["raw_text"] = raw.text
        return out
    mode = raw.bbox_units or bbox_mode
    for name in FIELDS[doc_type]:
        f: FieldOut = getattr(page.fields, name)
        item: dict[str, Any] = {"page": 1, "value": f.value, "confidence": f.confidence}
        problems = []
        if _confidence(f.confidence) is None:
            problems.append(f"confidence not in [0, 1]: {f.confidence!r}")
            item["confidence"] = "0"
        if f.bbox is not None:
            item["bbox_raw"] = f.bbox
            mapped = map_bbox(f.bbox, mode, size, sent)
            if mapped is not None:
                item["bbox"] = mapped
        if name in MONEY_FIELDS and f.value is not None:
            try:
                item["value_decimal"] = str(parse_money(f.value))
            except ValueError as e:
                problems.append(str(e))
        if problems:
            item["invalid"] = "; ".join(problems)
        out["fields"][name] = item
    out["valid"] = True
    out["bbox_mode"] = mode
    out["bbox_trusted"] = mode != "untrusted"
    return out


# ---------------------------------------------------------------- pages and runs


def doc_type_of(png: Path) -> str:
    doc_type = re.sub(r"^\d+_", "", png.stem)
    if doc_type not in FIELDS:
        raise ValueError(f"unknown document type in file name: {png.name}")
    return doc_type


class ConfigMismatch(Exception):
    pass


class OutNotEmpty(Exception):
    pass


def written_files(out: Path) -> list[Path]:
    """Page files and the summary of a run folder (what --fresh deletes)."""
    files = sorted(out.glob("bundle_*/*.json"))
    summary = out / "run.json"
    return files + [summary] if summary.exists() else files


def sent_size(size: tuple[int, int], max_side: int) -> tuple[int, int]:
    """Size after scaling the long side down to max_side (0 or a larger max_side: unchanged)."""
    w, h = size
    long = max(w, h)
    if max_side <= 0 or long <= max_side:
        return (w, h)
    return (max(1, (w * max_side + long // 2) // long), max(1, (h * max_side + long // 2) // long))


def page_image(png: Path, max_side: int) -> tuple[bytes, tuple[int, int], tuple[int, int]]:
    """(PNG bytes to send, page size, sent size)."""
    data = png.read_bytes()
    with Image.open(io.BytesIO(data)) as im:
        size = im.size
        sent = sent_size(size, max_side)
        if sent != size:
            buf = io.BytesIO()
            im.resize(sent, Image.Resampling.LANCZOS).save(buf, format="PNG")
            data = buf.getvalue()
    return data, size, sent


def extract_page(
    png: Path,
    backend: Backend,
    bbox_mode: str,
    template: str,
    prompt_sha: str,
    max_side: int = 0,
) -> dict[str, Any]:
    doc_type = doc_type_of(png)
    image, size, sent = page_image(png, max_side)
    request = PageRequest(
        image_png=image,
        doc_type=doc_type,
        fields=FIELDS[doc_type],
        prompt_text=render_prompt(template, doc_type),
        prompt_version=PROMPT_NAME,
        json_schema=json_schema(doc_type),
    )
    raw = backend.extract(request)
    record: dict[str, Any] = {
        "doc_id": f"{png.parent.name}:{doc_type}",
        "doc_type": doc_type,
        "source_png": f"{png.parent.name}/{png.name}",
        "page_size": list(size),
        "image_size_sent": list(sent),
        "max_side": max_side,
        "extractor": f"{raw.backend}:{raw.model}@{PROMPT_NAME}",
        "backend": raw.backend,
        "model": raw.model,
        "model_digest": raw.model_digest,
        "prompt_version": PROMPT_NAME,
        "prompt_sha256": prompt_sha,
        "seconds": raw.seconds,
        "tokens_in": raw.tokens_in,
        "tokens_out": raw.tokens_out,
        "thinking_leaked": raw.thinking_leaked,
        "error": None,
    }
    record.update(postprocess(raw, doc_type, bbox_mode, size, sent))
    return record


def parse_bundles(spec: str, split: str = "dev") -> list[int]:
    numbers: list[int] = []
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        start, stop = int(lo), int(hi or lo)
        if start < 1 or stop < start:
            raise ValueError(f"bad bundle range: {part!r}")
        numbers.extend(range(start, stop + 1))
    if split == "dev":
        if max(numbers) > DEV_MAX_BUNDLE:
            raise ValueError(
                f"bundles above {DEV_MAX_BUNDLE} are the held-out report split; "
                f"development runs use 1-{DEV_MAX_BUNDLE} (ADR-016)"
            )
    elif split == "test":
        if min(numbers) <= DEV_MAX_BUNDLE or max(numbers) > TEST_MAX_BUNDLE:
            raise ValueError(
                f"the test split is bundles {DEV_MAX_BUNDLE + 1}-{TEST_MAX_BUNDLE}; "
                f"tuning uses 1-{DEV_MAX_BUNDLE} (ADR-018)"
            )
    else:
        raise ValueError(f"split must be one of {SPLITS}, got {split!r}")
    return sorted(set(numbers))


def _dump(path: Path, obj: Any) -> None:
    """Write JSON atomically: a file that exists is complete, even after Ctrl+C."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)


def check_config(out: Path, config: dict[str, Any]) -> None:
    path = out / "run_config.json"
    if path.exists():
        old = json.loads(path.read_text())
        if old != config:
            diff = sorted(k for k in set(old) | set(config) if old.get(k) != config.get(k))
            raise ConfigMismatch(
                f"{out} holds a run with another configuration ({', '.join(diff)}); "
                "use a new --out folder"
            )


def run(
    rendered: Path,
    bundles: list[int],
    out: Path,
    backend: Backend,
    bbox_mode: str,
    max_side: int = 0,
    split: str = "dev",
    resume: bool = False,
    fresh: bool = False,
) -> dict[str, Any]:
    template, prompt_sha = load_prompt()
    config = {
        "backend": backend.name,
        "model": getattr(backend, "model", None),
        "bbox_mode": bbox_mode,
        "max_side": max_side,
        "prompt_version": PROMPT_NAME,
        "prompt_sha256": prompt_sha,
        "split": split,
        "backend_config": backend.run_config(),
    }
    if resume and fresh:
        raise ValueError("--resume and --fresh cannot be used together")
    old = written_files(out)
    if fresh:
        for path in old:
            path.unlink()
        print(f"fresh: deleted {len(old)} files in {out}", flush=True)
    elif old and not resume:
        raise OutNotEmpty(
            f"{out} already has pages; use --resume to continue or --fresh to delete them "
            "and start over"
        )
    if resume:
        check_config(out, config)
    _dump(out / "run_config.json", config)
    pngs = []
    for n in bundles:
        folder = rendered / f"bundle_{n:04d}"
        found = sorted(folder.glob("*.png"))
        if not found:
            raise FileNotFoundError(f"no pages in {folder}")
        pngs.extend(found)
    pages, skipped = [], 0
    for i, png in enumerate(pngs, start=1):
        path = out / png.parent.name / f"{png.stem}.json"
        if resume and path.exists():
            pages.append(json.loads(path.read_text()))
            skipped += 1
            continue
        try:
            record = extract_page(png, backend, bbox_mode, template, prompt_sha, max_side)
        except BackendUnavailable as e:
            # No page file for this page: the failure says nothing about the page (ADR-022).
            written = len(list(out.glob("bundle_*/*.json")))
            raise BackendUnavailable(
                f"{e}; nothing written for {png.parent.name}/{png.name}; "
                f"{written} pages written in {out}"
            ) from e
        _dump(path, record)
        pages.append(record)
        status = "ok" if record["valid"] else f"ERROR {record['error']}"
        print(
            f"[{i}/{len(pngs)}] {record['source_png']}: {record['seconds']}s {status}", flush=True
        )
    if skipped:
        print(f"resumed: {skipped} pages already written, {len(pages) - skipped} new", flush=True)
    seconds = [Decimal(p["seconds"]) for p in pages]
    first = pages[0]
    summary = {
        "backend": first["backend"],
        "model": first["model"],
        "model_digest": first["model_digest"],
        "prompt_version": PROMPT_NAME,
        "prompt_sha256": prompt_sha,
        "bbox_mode": bbox_mode,
        "max_side": max_side,
        "split": split,
        "bundles": bundles,
        "pages": len(pages),
        "pages_valid": sum(p["valid"] for p in pages),
        "pages_error": sum(not p["valid"] for p in pages),
        "thinking_leaked": sum(p["thinking_leaked"] for p in pages),
        "thinking_stripped": sum(p["thinking_stripped"] for p in pages),
        "fields_invalid": sum("invalid" in f for p in pages for f in p["fields"].values()),
        "seconds_total": str(sum(seconds, Decimal(0))),
        "seconds_per_page_mean": str(
            (sum(seconds, Decimal(0)) / len(seconds)).quantize(Decimal("0.001"))
        ),
        "seconds_per_page_max": str(max(seconds)),
    }
    _dump(out / "run.json", summary)
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Extract fields from rendered pages")
    ap.add_argument("--rendered", default="data/rendered/v1")
    ap.add_argument("--bundles", required=True, help="e.g. 1-5 or 1,3,7 (at most 100)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--split", choices=SPLITS, default="dev", help="test allows only 101-200")
    ap.add_argument("--max-side", type=int, default=0, help="long side in px; 0 = full size")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true", help="skip pages already written")
    mode.add_argument(
        "--fresh", action="store_true", help="delete the pages already in --out, then start over"
    )
    args = ap.parse_args(argv)
    out = Path(args.out)
    try:
        bundles = parse_bundles(args.bundles, args.split)
        if args.max_side < 0:
            raise ValueError(f"--max-side must be 0 or positive, got {args.max_side}")
        bbox_mode = os.environ.get("BBOX_MODE", "")
        if bbox_mode not in BBOX_MODES:
            raise SettingsError(f"BBOX_MODE must be one of {BBOX_MODES}, got {bbox_mode!r}")
        backend = get_backend(os.environ)
        summary = run(
            Path(args.rendered),
            bundles,
            out,
            backend,
            bbox_mode,
            max_side=args.max_side,
            split=args.split,
            resume=args.resume,
            fresh=args.fresh,
        )
    except (ValueError, SettingsError, ConfigMismatch, OutNotEmpty) as e:
        print(f"error: {e}")
        return 2
    except BackendUnavailable as e:
        print(f"error: backend unavailable: {e}; run the same command to resume")
        return 3
    except KeyboardInterrupt:
        written = len(list(out.glob("bundle_*/*.json")))
        print(f"\nstopped: {written} pages written in {out}; run the same command to resume")
        return 130
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0 if summary["pages_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
