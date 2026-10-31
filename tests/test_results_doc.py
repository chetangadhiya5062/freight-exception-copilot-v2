"""M19.1: every number in docs/results.md is found in the source it cites.

A line with a number must end with one or more citations:
  [results/<file>.json: <key.path>]       the value at that key path in a results/ file
  [ledger: <step>; <date>; <metric start>] the Value cell of one row of the PROGRESS.md ledger
A number must appear inside a cited source (the JSON value at the key path, or that row's Value
cell), never elsewhere in the file or the row. A number of one digit also needs a witness: a cited
JSON key whose value equals it exactly, or (ledger) the word after it, or its two neighbours,
read the same way in the Value cell. Dates, step ids, `E1`, `Gate 3`, `ADR-044`, `top-3`, `10 digits`
and inline code are labels, not numbers. No measurement is made here."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "results.md"
PROGRESS = ROOT / "PROGRESS.md"

CITATION = re.compile(r"\[((?:results/[^\]:]+: [^\]]+)|(?:ledger: [^\]]+))\]")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
LABELS = [
    re.compile(p)
    for p in (
        r"\b[MR]\d+(?:\.\d+)?\b",
        r"\bE\d\b",
        r"\bGate \d\b",
        r"\bADR-\d+\b",
        r"\b[Tt]op-\d\b",
        r"\b\d+ digits\b",
    )
]
HEADINGS = [
    "What the system does",
    "E1 extraction",
    "E2 classification and the Gate 2 decision",
    "R7 review routing",
    "Gate 3: crash, injection and timed run",
    "Traces and cost",
    "Tests and coverage",
    "One-command demo",
    "Not reproducible",
    "Limitations",
    "Resume bullets",
]
SYNTHETIC_JSON = (
    "results/m06_reconciliation.json",
    "results/m08_e1.json",
    "results/r7_review_routing.json",
)
SYNTHETIC_LEDGER = ("Gate 3 check", "Golden case trace", "Demo gate", "Injection tests")


class Source:
    def __init__(self, kind, text, exact=None, ref=""):
        self.kind = kind  # "json" or "ledger"
        self.text = text
        self.exact = exact  # the value itself when the key holds a plain int or string
        self.ref = ref


def ledger_rows(progress_text):
    """Rows of the Numbers ledger as (metric, value, step, date, source)."""
    section = progress_text.split("## Numbers ledger", 1)[1].split("## Learning backlog", 1)[0]
    rows = []
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if cells[0] == "Metric" or cells[0].startswith("---"):
            continue
        rows.append(tuple(cells))
    return rows


def load_json(name):
    # parse_float=str keeps the text of every decimal: no float is ever built
    return json.loads((ROOT / name).read_text(), parse_float=str)


def resolve(raw, rows, load=load_json):
    """Turn one citation into a Source, or raise ValueError saying why it does not resolve."""
    if raw.startswith("ledger: "):
        step, date, prefix = (p.strip() for p in raw[len("ledger: ") :].split(";"))
        hits = [r for r in rows if r[2] == step and r[3] == date and r[0].startswith(prefix)]
        if len(hits) != 1:
            raise ValueError(f"{len(hits)} ledger rows match [{raw}]")
        row = hits[0]
        if "scratch" in row[4] or "curl against" in row[4]:
            raise ValueError(f"[{raw}] has no reproducible source (scratch or curl run)")
        return Source("ledger", row[1], ref=raw)
    name, path = raw.split(": ", 1)
    try:
        value = load(name)
        for key in path.split("."):
            value = value[int(key)] if isinstance(value, list) else value[key]
    except (OSError, KeyError, IndexError, ValueError) as e:
        raise ValueError(f"cannot resolve [{raw}]: {e!r}") from e
    exact = value if isinstance(value, (int, str)) and not isinstance(value, bool) else None
    return Source("json", json.dumps(value, sort_keys=True), exact, raw)


def strip_noise(line):
    line = CITATION.sub(" ", line)
    line = re.sub(r"`[^`]*`", " ", line)
    line = re.sub(r"\d{4}-\d{2}-\d{2}", " ", line)
    for label in LABELS:
        line = label.sub(" ", line)
    return line


def tokens(text):
    out = []
    for raw in text.lower().split():
        raw = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", raw)
        out.extend(re.sub(r"[^a-z0-9. ]", " ", raw).split())
    return out


def has_number(num, text):
    return re.search(rf"(?<![\w.]){re.escape(num)}(?!\w|\.\d)", text) is not None


def witnessed(i, toks, source):
    """A one-digit number at toks[i] is read in context in a ledger Value cell."""
    padded = f" {' '.join(tokens(source.text))} "
    prev = toks[i - 1] if i > 0 else None
    nxt = toks[i + 1] if i + 1 < len(toks) else None
    if nxt and nxt.isalpha() and f" {toks[i]} {nxt} " in padded:
        return True
    if not (nxt and nxt.isalpha()) and prev and prev.isalpha() and f" {prev} {toks[i]} " in padded:
        return True
    run = [t for t in (prev, toks[i], nxt) if t]
    return len(run) > 1 and f" {' '.join(run)} " in padded


def number_ok(i, toks, sources):
    num = toks[i]
    for s in sources:
        if not has_number(num, s.text):
            continue
        if len(num) > 1:
            return True
        if s.kind == "json" and s.exact is not None and str(s.exact) == num:
            return True
        if s.kind == "ledger" and witnessed(i, toks, s):
            return True
    return False


def bad_numbers(toks, sources):
    return [
        toks[i]
        for i in range(len(toks))
        if NUMBER.fullmatch(toks[i]) and not number_ok(i, toks, sources)
    ]


def check_line(line, rows, load=load_json):
    """Errors for one line of the document (an empty list if every number is found)."""
    toks = tokens(strip_noise(line))
    if not any(NUMBER.fullmatch(t) for t in toks):
        return []
    cited = CITATION.findall(line)
    if not cited:
        return [f"number without a citation: {line!r}"]
    try:
        sources = [resolve(c, rows, load) for c in cited]
    except ValueError as e:
        return [str(e)]
    return [f"{n} not found in its cited source: {line!r}" for n in bad_numbers(toks, sources)]


def sections(text):
    out, name = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            name = line[3:].strip()
            out[name] = []
        elif name:
            out[name].append(line)
    return out


def check_resume(text, rows, load=load_json):
    errors = []
    parts = sections(text)
    bullets = [b for b in parts.get("Resume bullets", []) if b.startswith("- ")]
    if not 5 <= len(bullets) <= 8:
        errors.append(f"{len(bullets)} resume bullets, expected 5 to 8")
    body = "\n".join(
        line for name, lines in parts.items() if name != "Resume bullets" for line in lines
    )
    body_numbers = {t for t in tokens(strip_noise(body)) if NUMBER.fullmatch(t)}
    for b in bullets:
        low = b.lower()
        cited = CITATION.findall(b)
        if not cited:
            errors.append(f"resume bullet without a citation: {b!r}")
        for t in tokens(strip_noise(b)):
            if NUMBER.fullmatch(t) and t not in body_numbers:
                errors.append(f"resume number {t} is not in the sections above: {b!r}")
        synthetic = any(c.split(":")[0] in SYNTHETIC_JSON for c in cited) or any(
            c.startswith("ledger: ") and c.split(";")[2].strip().startswith(SYNTHETIC_LEDGER)
            for c in cited
        )
        if synthetic and "synthetic" not in low:
            errors.append(f"resume bullet from synthetic data lacks the word synthetic: {b!r}")
        if "timed" in low and not ("fake model" in low and "model latency 0" in low):
            errors.append(f"timing bullet lacks fake model / model latency 0: {b!r}")
        if any(c.startswith("results/r7_review_routing.json") for c in cited) and (
            "no held-out set" not in low
        ):
            errors.append(f"R7 bullet lacks 'no held-out set': {b!r}")
    if not any("timed" in b.lower() for b in bullets):
        errors.append("no resume bullet for the timed proposal run")
    return errors


def check_doc(text, rows, load=load_json):
    errors = []
    present = [line[3:].strip() for line in text.splitlines() if line.startswith("## ")]
    if present != HEADINGS:
        errors.append(f"headings are {present}, expected {HEADINGS}")
    for line in text.splitlines():
        errors += check_line(line, rows, load)
    return errors + check_resume(text, rows, load)


@pytest.fixture(scope="module")
def rows():
    return ledger_rows(PROGRESS.read_text())


@pytest.fixture(scope="module")
def doc():
    return DOC.read_text()


# --- the real document ---------------------------------------------------------------------


def test_doc_has_every_number_in_its_cited_source(doc, rows):
    assert check_doc(doc, rows) == []


def test_what_the_system_does_is_five_lines(doc):
    lines = [x for x in sections(doc)["What the system does"] if x.strip()]
    assert len(lines) == 5 and all(x.startswith("- ") for x in lines)


def test_every_ledger_row_parses_into_five_cells():
    section = (
        PROGRESS.read_text().split("## Numbers ledger", 1)[1].split("## Learning backlog", 1)[0]
    )
    table = [x for x in section.splitlines() if x.startswith("|")]
    for line in table:
        assert len(line.strip().strip("|").split(" | ")) == 5, line


def test_not_reproducible_names_every_scratch_or_curl_step(doc, rows):
    section = "\n".join(sections(doc)["Not reproducible"])
    steps = {r[2] for r in rows if "scratch" in r[4] or "curl against" in r[4]}
    assert steps
    for step in steps:
        assert step in section, step


def test_not_reproducible_lists_no_numbers(doc):
    section = "\n".join(sections(doc)["Not reproducible"])
    assert not [t for t in tokens(strip_noise(section)) if NUMBER.fullmatch(t)]


def test_every_number_is_really_checked(doc, rows):
    """Change each number of each cited line in turn: the checker must notice."""
    checked = 0
    for line in doc.splitlines():
        cited = CITATION.findall(line)
        toks = tokens(strip_noise(line))
        if not cited or not any(NUMBER.fullmatch(t) for t in toks):
            continue
        sources = [resolve(c, rows) for c in cited]
        for i, t in enumerate(toks):
            if NUMBER.fullmatch(t):
                wrong = str(int(t) + 1000003) if t.isdigit() else t + "9999"
                changed = toks[:i] + [wrong] + toks[i + 1 :]
                assert wrong in bad_numbers(changed, sources), (t, line)
                checked += 1
    assert checked > 50


def test_a_tampered_number_in_the_document_fails(doc, rows):
    assert check_doc(doc.replace("0.987", "0.986", 1), rows)


def test_a_dropped_citation_fails(doc, rows):
    line = next(x for x in doc.splitlines() if "0.882" in x)
    assert check_doc(doc.replace(line, CITATION.sub("", line), 1), rows)


# --- the checker itself, on small inputs ---------------------------------------------------

ROW = (
    "Gate 3 check",
    "6 passed, 0 skipped (0 duplicate writes); 5 cases, max 0.105 s, limit 300 s each",
    "M18.1",
    "2026-10-31",
    "make gate3 (3 tests, 4 files)",
)
CITE = "[ledger: M18.1; 2026-10-31; Gate 3 check]"
FAKE = {"results/x.json": {"a": {"n": 4, "ratio": "0.217", "zero": 0, "hits": {"x": 9}}}}


def fake_load(name):
    return FAKE[name]


def test_ledger_number_found_in_value_cell():
    assert check_line(f"- 6 passed, 0 skipped, max 0.105 s {CITE}", [ROW]) == []


def test_one_digit_number_needs_its_word():
    assert check_line(f"- 6 cases {CITE}", [ROW])
    assert check_line(f"- 5 passed {CITE}", [ROW])
    assert check_line(f"- 5 cases {CITE}", [ROW]) == []


def test_one_digit_number_only_elsewhere_in_the_row_fails():
    # 3 and 4 are in the Source cell only
    assert check_line(f"- 3 tests {CITE}", [ROW])
    assert check_line(f"- 4 files {CITE}", [ROW])


def test_number_outside_the_cited_row_fails():
    other = ("Other", "7 cases", "M18.1", "2026-10-31", "x")
    assert check_line(f"- 7 cases {CITE}", [ROW, other])
    assert check_line("- 7 cases [ledger: M18.1; 2026-10-31; Other]", [ROW, other]) == []


def test_number_without_a_citation_fails():
    assert check_line("- 6 passed", [ROW])
    assert check_line("- no figure here", [ROW]) == []


def test_digit_boundaries():
    assert check_line(f"- limit 30 s {CITE}", [ROW])
    assert check_line(f"- max 0.10 s {CITE}", [ROW])
    assert check_line(f"- limit 300 s {CITE}", [ROW]) == []


def test_labels_dates_and_code_are_not_numbers():
    line = f"- In M18.1 on 2026-10-31, `make gate3` passed (ADR-044, Gate 3, E1, top-3) {CITE}"
    assert check_line(line, [ROW]) == []
    assert check_line("- Gate 3 at M18.1 on 2026-10-31, `run 12`", [ROW]) == []


def test_json_value_at_key_path():
    ok = "- ratio 0.217 [results/x.json: a.ratio]"
    assert check_line(ok, [], fake_load) == []
    assert check_line("- ratio 0.218 [results/x.json: a.ratio]", [], fake_load)
    assert check_line("- 83 [results/x.json: a.ratio]", [], fake_load)


def test_json_one_digit_needs_an_exact_value():
    assert check_line("- 4 [results/x.json: a.n]", [], fake_load) == []
    assert check_line("- 0 [results/x.json: a.zero]", [], fake_load) == []
    assert check_line("- 9 [results/x.json: a.hits]", [], fake_load)  # inside a dict, not equal
    assert check_line("- 4 [results/x.json: a.ratio]", [], fake_load)
    assert check_line("- 4 [results/x.json: a]", [], fake_load)  # 4 only nested


def test_unresolved_citations_fail():
    assert check_line("- 4 [results/x.json: a.missing]", [], fake_load)
    assert check_line("- 4 [results/nope.json: a.n]", [], fake_load)
    assert check_line("- 6 passed [ledger: M99; 2026-10-31; Gate 3 check]", [ROW])
    assert check_line("- 6 passed [ledger: M18.1; 2026-10-30; Gate 3 check]", [ROW])


def test_a_scratch_row_cannot_be_cited():
    scratch = ("Hand mutants caught", "12 of 12", "M15.2", "2026-10-26", "scratch run")
    assert check_line("- 12 of 12 [ledger: M15.2; 2026-10-26; Hand mutants]", [scratch])


def test_ambiguous_ledger_citation_fails():
    twin = (*ROW[:1], "6 passed", *ROW[2:])
    assert check_line(f"- 6 passed {CITE}", [ROW, twin])


def test_ledger_sequence_witness():
    row = ("Trace", "15; 5; 1; 299 / 22", "M18.1", "2026-10-31", "cmd")
    cite = "[ledger: M18.1; 2026-10-31; Trace]"
    assert check_line(f"- spans, tool spans, model spans: 15; 5; 1 {cite}", [row]) == []
    assert check_line(f"- spans: 15; 1; 5 {cite}", [row])


def _doc_with_bullets(bullets):
    head = "## Resume bullets\n"
    return "## E1 extraction\n- value 0.987 and 2570 and 6 passed\n" + head + "\n".join(bullets)


E1_CITE = "[results/m08_e1.json: candidate.overall.norm_accuracy]"


def test_resume_needs_5_to_8_bullets(rows):
    good = f"- Built extraction with accuracy 0.987 on synthetic pages {E1_CITE}"
    assert check_resume(_doc_with_bullets([good] * 4), rows)
    assert check_resume(_doc_with_bullets([good] * 9), rows)


def test_resume_number_must_be_in_the_sections_above(rows):
    text = _doc_with_bullets(
        [f"- accuracy 0.987 on synthetic pages {E1_CITE}", f"- accuracy 0.882 synthetic {E1_CITE}"]
    )
    errors = check_resume(text, rows)
    assert any("0.882" in e and "not in the sections above" in e for e in errors)
    assert not any("0.987" in e and "not in the sections above" in e for e in errors)


def test_resume_caveats_are_required(rows):
    synthetic = _doc_with_bullets([f"- accuracy 0.987 {E1_CITE}"])
    assert any("synthetic" in e for e in check_resume(synthetic, rows))
    timing = _doc_with_bullets(["- timed run of synthetic cases [results/x.json: a.n]"])
    assert any("fake model" in e for e in check_resume(timing, rows))
    r7 = "[results/r7_review_routing.json: vlm_errors]"
    held = _doc_with_bullets([f"- synthetic fields, 33 errors {r7}"])
    assert any("R7 bullet lacks" in e for e in check_resume(held, rows))
    fine = _doc_with_bullets([f"- synthetic fields, no held-out set, 33 errors {r7}"])
    assert not any("R7 bullet lacks" in e for e in check_resume(fine, rows))
