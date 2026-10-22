"""CBP rulings test set for tariff classification (M09.1, ADR-019).

    uv run python -m freight_exceptions.rulings collect --out data/rulings/cbp_v1.jsonl
    uv run python -m freight_exceptions.rulings sample --data data/rulings/cbp_v1.jsonl \\
        --out data/rulings/cbp_v1_hand_check.csv
    uv run python -m freight_exceptions.rulings check --data data/rulings/cbp_v1.jsonl \\
        --hand-check data/rulings/cbp_v1_hand_check.csv

`collect` reads the public CROSS JSON API (rulings.cbp.gov) the way its search page does:
read-only, one request per second, no login. Rulings are picked by a rule fixed before the
first run (HEADINGS, WINDOW, QUOTA): New York rulings in the window, classified under exactly
one 10-digit code outside Chapters 98 and 99 that lies in a listed heading, never revoked or
modified, newest first. The description is the ruling's own text from the first sentence
after the procedural ones ("In your letter ...") up to the first sentence that reasons about
classification; whitespace is collapsed and nothing else is changed. A ruling whose excerpt
leaks its code, names the addressee, carries contact data or is garbled, and a ruling that a
later correction replaces, is skipped and counted, never edited. Names, addresses and the
full text are never stored.

`check` validates a JSONL file offline with the same rules. `sample` picks the 10 rulings for
the hand check with a fixed seed; Chetan fills in the CSV."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import os
import random
import re
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from .modelio import BackendError, BackendTimeout, Transport, http_transport

RULE_VERSION = "cbp-rulings-v1"
API = "https://rulings.cbp.gov/api"
RULING_URL = "https://rulings.cbp.gov/ruling/{}"
HEADINGS = ("8443", "8471", "8473", "8504", "8517", "8528", "8544")
WINDOW = (dt.date(2022, 1, 1), dt.date(2026, 9, 30))  # HS 2022 in force; fixed end date
QUOTA = 14  # per heading, newest first: at most 98 rulings
COUNT_RANGE = (50, 100)
DESC_LEN = (80, 2000)
PAGE_SIZE = 100
MAX_PAGES = 10
MAX_REQUESTS = 400
PAUSE_S = 1.0
TIMEOUT_S = 30.0
HEADERS = {
    "Accept": "application/json",
    "User-Agent": "freight-exception-copilot/0.1 (M09.1 rulings test set; read-only)",
}
SAMPLE_SIZE = 10
SAMPLE_SEED = 42
HAND_COLUMNS = (
    "ruling",
    "hts_code",
    "source_url",
    "description_ok",
    "code_ok",
    "checked_on",
    "note",
)

SALUTATION = re.compile(r"Dear\s+([^:]{1,60}):")  # no \b: some texts run "NetherlandsDear"
# a sentence ends at . ! ? before a capital, but not after an initial ("R.A.Example", "U.S.")
BOUNDARY = re.compile(r"(?<!\b[A-Z])[.!?][\"”’)]*\s*(?=[A-Z“\"])")
PROCEDURAL = re.compile(
    r"your (?:letter|request|correspondence|e-?mail|submission|inquiry)|requested a"
    r"|ruling request|on behalf|in response|this replaces|in reply|clerical"
    r"|\bincorrect(?:ly)?\b|\bcorrect(?:ed|ion)\b|\breturned\b|as requested",
    re.I,
)
SUPERSEDES = re.compile(r"(?:replaces|correction to) Ruling (?:Number|No\.?)\s*(N\d{6})", re.I)
GLUED = re.compile(r"[a-z]{2,}[A-Z][a-z]*|[a-z]{2}[.)][A-Za-z]{2}")  # "specifPhilips", "ms.Th"
MAX_GLUED = 4  # distinct glued words that mark a text garbled by PDF conversion
STOP = re.compile(
    r"htsus|harmonized tariff|\b(?:sub)?headings?\b|classif|\bnotes?\b|\bGRIs?\b"
    r"|general rules?|explanatory|tariff|rate of duty|provides for|you suggest|you propose",
    re.I,
)
DOTTED_CODE = re.compile(r"\d{4}\.\d{2}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
WEB = re.compile(r"https?://|www\.", re.I)
PHONE = re.compile(r"\(?\b\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")
HONORIFIC = re.compile(r"\b(?:Mr|Ms|Mrs|Dr)\.")


class RulingsError(Exception):
    pass


class Ruling(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ruling: StrictStr = Field(pattern=r"^N\d{6}$")
    date: StrictStr = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    hts_code: StrictStr = Field(pattern=r"^\d{4}\.\d{2}\.\d{4}$")
    subject: StrictStr = Field(min_length=1)
    description: StrictStr
    source_url: StrictStr
    text_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")


# ---------------------------------------------------------------- text rules


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def sentences(body: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in BOUNDARY.finditer(body):
        spans.append((start, m.end()))
        start = m.end()
    if start < len(body):
        spans.append((start, len(body)))
    return spans


def surname(text: str) -> Optional[str]:
    m = SALUTATION.search(collapse(text))
    if not m:
        return None
    words = re.findall(r"[A-Za-z][A-Za-z'-]+", m.group(1))
    return words[-1] if words else None


def excerpt(text: str) -> tuple[Optional[str], str]:
    """(description, "") or (None, skip reason). The description is a verbatim span of the
    collapsed text: procedural sentences after the salutation are skipped, and it ends
    before the first sentence with a classification cue."""
    flat = collapse(text)
    m = SALUTATION.search(flat)
    if not m:
        return None, "no_salutation"
    body = flat[m.end() :]
    spans = sentences(body)
    i = 0
    while i < len(spans) and PROCEDURAL.search(body[slice(*spans[i])]):
        i += 1
    j = i
    while j < len(spans) and not STOP.search(body[slice(*spans[j])]):
        j += 1
    if j == i:
        return None, "no_description"
    return body[spans[i][0] : spans[j - 1][1]].strip(), ""


def code_leak(text: str, code: str) -> bool:
    """Any dotted code, or the ruling's own heading, subheading, 8-digit or full code
    written as a whole word without dots."""
    if DOTTED_CODE.search(text):
        return True
    digits = code.replace(".", "")
    return any(re.search(rf"\b{digits[:n]}\b", text) for n in (4, 6, 8, 10))


def contact_data(text: str) -> bool:
    return any(p.search(text) for p in (EMAIL, WEB, PHONE, HONORIFIC))


def names(text: str, person: Optional[str]) -> bool:
    return bool(person and len(person) >= 3 and re.search(rf"\b{re.escape(person)}\b", text, re.I))


def text_problem(description: str, subject: str, code: str, person: Optional[str]) -> str:
    """First failed rule, in a fixed order, or ""."""
    both = f"{subject}\n{description}"
    if code_leak(both, code):
        return "code_leak"
    if contact_data(both):
        return "contact_data"
    if names(both, person):
        return "addressee_name"
    if len(set(GLUED.findall(description))) >= MAX_GLUED:
        return "garbled_text"
    if len(description) < DESC_LEN[0]:
        return "too_short"
    if len(description) > DESC_LEN[1]:
        return "too_long"
    return ""


# ---------------------------------------------------------------- CROSS metadata


def main_codes(tariffs: Optional[str]) -> list[str]:
    codes = [c.strip() for c in re.split(r"[,;]", tariffs or "") if c.strip()]
    return [c for c in codes if c[:2] not in ("98", "99")]


def meta_reason(meta: dict[str, Any], heading: str) -> str:
    """Why a search hit is not a candidate for `heading`, or "" when it is."""
    if not re.fullmatch(r"N\d{6}", str(meta.get("rulingNumber"))):
        return "not_ny_number"
    if meta.get("collection") != "ny":
        return "not_ny_collection"
    day = dt.date.fromisoformat(str(meta.get("rulingDate"))[:10])
    if not WINDOW[0] <= day <= WINDOW[1]:
        return "outside_window"
    if "Classification" not in (meta.get("categories") or ""):
        return "not_classification"
    if meta.get("revokedBy") or meta.get("modifiedBy") or meta.get("operationallyRevoked"):
        return "revoked_or_modified"
    codes = main_codes(meta.get("tariffs"))
    if len(codes) != 1:
        return "not_one_code"
    if not codes[0].startswith(heading + "."):
        return "other_heading"
    if not re.fullmatch(r"\d{4}\.\d{2}\.\d{4}", codes[0]):
        return "not_10_digits"
    return ""


@dataclass
class Cross:
    """Polite, read-only CROSS client: one request at a time, a pause between requests, a
    request cap, no retries."""

    transport: Transport = http_transport
    sleep: Callable[[float], None] = time.sleep
    pause_s: float = PAUSE_S
    max_requests: int = MAX_REQUESTS
    requests: int = 0

    def get(self, path: str) -> Any:
        if self.requests >= self.max_requests:
            raise RulingsError(f"request cap of {self.max_requests} reached")
        if self.requests:
            self.sleep(self.pause_s)
        self.requests += 1
        try:
            raw = self.transport("GET", f"{API}/{path}", None, HEADERS, TIMEOUT_S)
        except (BackendError, BackendTimeout) as e:
            raise RulingsError(f"CROSS request failed ({path}): {e}") from e
        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            raise RulingsError(f"CROSS answer is not JSON ({path})") from e

    def search(self, heading: str, page: int) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(
            {
                "term": f"{heading}*",
                "collection": "NY",
                "commodityGrouping": "ALL",
                "sortBy": "DATE_DESC",
                "pageSize": PAGE_SIZE,
                "page": page,
            }
        )
        return self.get(f"search?{query}")["rulings"]

    def ruling(self, number: str) -> dict[str, Any]:
        detail = self.get(f"ruling/{number}")
        if detail.get("rulingNumber") != number:
            raise RulingsError(f"asked for {number}, CROSS answered {detail.get('rulingNumber')}")
        return detail


# ---------------------------------------------------------------- collect


@dataclass
class HeadingStats:
    search_pages: int = 0
    search_hits: int = 0
    filtered: Counter = field(default_factory=Counter)
    candidates: int = 0
    fetched: int = 0
    kept: int = 0
    skipped: Counter = field(default_factory=Counter)

    def as_dict(self) -> dict[str, Any]:
        return {
            "search_pages": self.search_pages,
            "search_hits": self.search_hits,
            "filtered": dict(sorted(self.filtered.items())),
            "candidates": self.candidates,
            "fetched": self.fetched,
            "kept": self.kept,
            "skipped": dict(sorted(self.skipped.items())),
        }


def candidates(cross: Cross, heading: str, stats: HeadingStats) -> list[dict[str, Any]]:
    """Every search hit that passes `meta_reason`, newest first. Pages until a page ends
    before the window or the hits run out."""
    found: dict[str, dict[str, Any]] = {}
    for page in range(1, MAX_PAGES + 1):
        hits = cross.search(heading, page)
        stats.search_pages += 1
        stats.search_hits += len(hits)
        for meta in hits:
            reason = meta_reason(meta, heading)
            if reason:
                stats.filtered[reason] += 1
            else:
                found[meta["rulingNumber"]] = meta
        last = hits[-1]["rulingDate"][:10] if hits else ""
        if len(hits) < PAGE_SIZE or last < WINDOW[0].isoformat():
            break
    else:
        raise RulingsError(f"{heading}: more than {MAX_PAGES} pages inside the window")
    stats.candidates = len(found)
    return sorted(found.values(), key=lambda m: (m["rulingDate"], m["rulingNumber"]), reverse=True)


def collect(cross: Cross) -> tuple[list[Ruling], dict[str, Any]]:
    records: list[Ruling] = []
    per_heading: dict[str, HeadingStats] = {}
    superseded: set[str] = set()  # replaced by a later correction ruling
    for heading in HEADINGS:
        stats = per_heading[heading] = HeadingStats()
        for meta in candidates(cross, heading, stats):
            if stats.kept == QUOTA:
                break
            number = meta["rulingNumber"]
            if number in superseded:
                stats.skipped["superseded"] += 1
                continue
            code = main_codes(meta["tariffs"])[0]
            text = cross.ruling(number)["text"] or ""
            stats.fetched += 1
            superseded.update(SUPERSEDES.findall(collapse(text)))
            description, reason = excerpt(text)
            subject = collapse(meta.get("subject") or "")
            if not reason and code not in text:
                reason = "code_not_in_text"
            if not reason:
                reason = text_problem(description, subject, code, surname(text))
            if reason:
                stats.skipped[reason] += 1
                continue
            records.append(
                Ruling(
                    ruling=number,
                    date=meta["rulingDate"][:10],
                    hts_code=code,
                    subject=subject,
                    description=description,
                    source_url=RULING_URL.format(number),
                    text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                )
            )
            stats.kept += 1
    for r in [r for r in records if r.ruling in superseded]:  # corrected under a later heading
        stats = per_heading[r.hts_code[:4]]
        stats.kept -= 1
        stats.skipped["superseded"] += 1
        records.remove(r)
    records.sort(key=lambda r: r.ruling)
    skipped = sum((s.skipped for s in per_heading.values()), Counter())
    report = {
        "rule": {
            "version": RULE_VERSION,
            "source": API,
            "collection": "NY",
            "headings": list(HEADINGS),
            "window": [WINDOW[0].isoformat(), WINDOW[1].isoformat()],
            "quota_per_heading": QUOTA,
            "description_chars": list(DESC_LEN),
        },
        "requests": cross.requests,
        "headings": {h: s.as_dict() for h, s in per_heading.items()},
        "kept": len(records),
        "skipped": dict(sorted(skipped.items())),
        "dropped_for_code_leak": skipped["code_leak"],
        "jsonl_sha256": hashlib.sha256(to_jsonl(records).encode("utf-8")).hexdigest(),
    }
    return records, report


def to_jsonl(records: list[Ruling]) -> str:
    return "".join(
        json.dumps(r.model_dump(), sort_keys=True, ensure_ascii=False) + "\n" for r in records
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- check


def record_errors(r: Ruling) -> list[str]:
    errors = []
    try:
        day = dt.date.fromisoformat(r.date)
    except ValueError:
        errors.append(f"date {r.date!r} is not a calendar date")
    else:
        if not WINDOW[0] <= day <= WINDOW[1]:
            errors.append(f"date {r.date} outside {WINDOW[0]}..{WINDOW[1]}")
    if r.hts_code[:2] in ("98", "99"):
        errors.append(f"code {r.hts_code} is in Chapter 98 or 99")
    if r.hts_code[:4] not in HEADINGS:
        errors.append(f"code {r.hts_code} is not in headings {', '.join(HEADINGS)}")
    if r.source_url != RULING_URL.format(r.ruling):
        errors.append(f"source_url must be {RULING_URL.format(r.ruling)}")
    problem = text_problem(r.description, r.subject, r.hts_code, None)
    if problem:
        errors.append(f"description or subject: {problem}")
    return errors


def load(path: Path) -> tuple[list[Ruling], list[str]]:
    if not path.exists():
        raise RulingsError(f"{path} missing; run make rulings")
    records, errors, seen = [], [], set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            r = Ruling.model_validate(json.loads(line))
        except json.JSONDecodeError as e:
            errors.append(f"line {n}: not JSON ({e.msg})")
            continue
        except ValidationError as e:
            errors += [
                f"line {n}: {'.'.join(map(str, err['loc'])) or 'record'}: {err['msg']}"
                for err in e.errors()
            ]
            continue
        errors += [f"line {n} {r.ruling}: {e}" for e in record_errors(r)]
        if r.ruling in seen:
            errors.append(f"line {n} {r.ruling}: duplicate ruling")
        seen.add(r.ruling)
        records.append(r)
    if not COUNT_RANGE[0] <= len(records) <= COUNT_RANGE[1]:
        errors.append(f"{len(records)} rulings, need {COUNT_RANGE[0]}-{COUNT_RANGE[1]}")
    return records, errors


def sample(records: list[Ruling]) -> list[Ruling]:
    ordered = sorted(records, key=lambda r: r.ruling)
    picks = random.Random(SAMPLE_SEED).sample(ordered, SAMPLE_SIZE)
    return sorted(picks, key=lambda r: r.ruling)


def _read_hand(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != HAND_COLUMNS:
            raise RulingsError(f"{path}: columns must be {','.join(HAND_COLUMNS)}")
        return list(reader)


def write_sample(path: Path, records: list[Ruling]) -> list[Ruling]:
    if path.exists():
        rows = _read_hand(path)
        if any(r[c] for r in rows for c in ("description_ok", "code_ok", "checked_on", "note")):
            raise RulingsError(f"{path} is already filled in; refusing to overwrite it")
    picks = sample(records)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(HAND_COLUMNS)
    for r in picks:
        w.writerow([r.ruling, r.hts_code, r.source_url, "", "", "", ""])
    _write(path, buf.getvalue())
    return picks


def hand_check(path: Path, records: list[Ruling]) -> tuple[int, list[str]]:
    """(rows filled in, errors). Complete when SAMPLE_SIZE rows are filled and all say yes."""
    if not path.exists():
        return 0, [f"{path} missing; run make rulings-sample"]
    rows = _read_hand(path)
    # The sample is the ids listed in the file itself (drawn once by `sample`); redrawing it from
    # the whole set would change it whenever a ruling is added.
    ids = [row["ruling"] for row in rows]
    if len(ids) != SAMPLE_SIZE or len(set(ids)) != SAMPLE_SIZE:
        return 0, [f"need {SAMPLE_SIZE} distinct rulings, found {len(ids)} rows"]
    by_id = {r.ruling: r for r in records}
    absent = [i for i in ids if i not in by_id]
    if absent:
        return 0, [f"{i}: not in the data; run make rulings-sample" for i in absent]
    expected = [by_id[i] for i in ids]
    filled, errors = 0, []
    for row, r in zip(rows, expected, strict=True):
        if (row["hts_code"], row["source_url"]) != (r.hts_code, r.source_url):
            errors.append(f"{r.ruling}: hts_code or source_url differs from the data")
        marks = (row["description_ok"], row["code_ok"])
        if any(m not in ("", "yes", "no") for m in marks):
            errors.append(f"{r.ruling}: description_ok and code_ok must be yes or no")
        if row["checked_on"]:
            try:
                dt.date.fromisoformat(row["checked_on"])
            except ValueError:
                errors.append(f"{r.ruling}: checked_on must be YYYY-MM-DD")
        if all(marks) and row["checked_on"]:
            filled += 1
        errors += [
            f"{r.ruling}: {name}=no"
            for name, m in zip(HAND_COLUMNS[3:5], marks, strict=True)
            if m == "no"
        ]
    return filled, errors


# ---------------------------------------------------------------- CLI


def _collect_summary(report: dict[str, Any]) -> str:
    lines = [f"{'heading':8} {'cands':>5} {'fetched':>7} {'kept':>4}  skipped"]
    for h, s in report["headings"].items():
        skipped = ", ".join(f"{k} {v}" for k, v in s["skipped"].items()) or "-"
        lines.append(f"{h:8} {s['candidates']:>5} {s['fetched']:>7} {s['kept']:>4}  {skipped}")
    lines.append(f"kept {report['kept']} rulings in {report['requests']} requests")
    lines.append(f"dropped for code leaks: {report['dropped_for_code_leak']}")
    lines.append(f"sha256 {report['jsonl_sha256']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="CBP rulings test set (M09.1)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    co = sub.add_parser("collect")
    co.add_argument("--out", required=True)
    sa = sub.add_parser("sample")
    sa.add_argument("--data", required=True)
    sa.add_argument("--out", required=True)
    ch = sub.add_parser("check")
    ch.add_argument("--data", required=True)
    ch.add_argument("--hand-check")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "collect":
            out = Path(args.out)
            records, report = collect(Cross())
            _write(out, to_jsonl(records))
            _write(
                out.with_name(f"{out.stem}_collect.json"),
                json.dumps(report, indent=1, sort_keys=True) + "\n",
            )
            print(_collect_summary(report))
            print(f"wrote {out} and {out.with_name(f'{out.stem}_collect.json')}")
            return 0
        records, errors = load(Path(args.data))
        if args.cmd == "sample":
            if errors:
                raise RulingsError(f"{args.data} fails check; run check first")
            for r in write_sample(Path(args.out), records):
                print(f"{r.ruling}  {r.hts_code}  {r.source_url}")
            print(f"wrote {args.out}: fill in description_ok, code_ok (yes/no) and checked_on")
            return 0
    except RulingsError as e:
        print(f"error: {e}")
        return 2
    except KeyboardInterrupt:
        print("stopped: nothing written")
        return 130
    linked = sum(r.source_url == RULING_URL.format(r.ruling) for r in records)
    per = Counter(r.hts_code[:4] for r in records)
    print(f"rulings: {len(records)} (need {COUNT_RANGE[0]}-{COUNT_RANGE[1]})")
    print(f"with source link: {linked}/{len(records)}")
    print("per heading: " + ", ".join(f"{h} {per[h]}" for h in HEADINGS))
    for e in errors:
        print(f"error: {e}")
    print("data: OK" if not errors else f"data: {len(errors)} errors")
    if args.hand_check is None:
        return 0 if not errors else 1
    try:
        filled, hand_errors = hand_check(Path(args.hand_check), records)
    except RulingsError as e:
        filled, hand_errors = 0, [str(e)]
    for e in hand_errors:
        print(f"hand check error: {e}")
    done = filled == SAMPLE_SIZE and not hand_errors
    status = "complete" if done else "pending Chetan"
    print(f"hand check: {filled}/{SAMPLE_SIZE} filled, {status} ({args.hand_check})")
    return 0 if not errors and done else 1


if __name__ == "__main__":
    raise SystemExit(main())
