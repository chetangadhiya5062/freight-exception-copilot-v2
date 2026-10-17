"""HTS subtree: polite USITC fetch, tree build (hierarchy, codes, curation, dated changes),
legal notes, structural checks and the M09.2 gate. All offline: USITC answers are synthetic."""

import datetime as dt
import hashlib
import json
import urllib.parse
from pathlib import Path

import pytest

from freight_exceptions import hts
from freight_exceptions.hts import (
    HtsError,
    Usitc,
    build,
    check,
    code_form,
    fetch,
    heading_rows,
    main,
    parse_notes,
    to_json,
    tree_errors,
)
from freight_exceptions.modelio import BackendTimeout
from freight_exceptions.rulings import Ruling
from freight_exceptions.rulings import load as load_rulings
from freight_exceptions.tariff_tree import Node, ProductFacts, load_legal_notes, load_tree, search

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "data" / "hts" / "usitc_snapshot.json"
CURATION = ROOT / "data" / "hts" / "curation.json"
TREE = ROOT / "data" / "tariff_tree_subset.json"
RULINGS = ROOT / "data" / "rulings" / "cbp_v1.jsonl"


def row(htsno: str, indent: int, description: str) -> dict:
    """An exportList row as USITC serves it, rate columns included."""
    return {
        "htsno": htsno,
        "indent": str(indent),
        "description": description,
        "superior": None if htsno else "true",
        "units": ["No."] if htsno else [],
        "general": "Free" if htsno else "",
        "special": "",
        "other": "35%" if htsno else "",
        "footnotes": [],
        "quotaQuantity": None,
        "additionalDuties": None,
    }


ROWS = {
    "8471": [
        row("8471", 0, "Automatic data processing machines and units thereof:"),
        row("8471.30.01.00", 1, "Portable automatic data processing machines"),
        row("", 1, "Other automatic data processing machines:"),
        row("8471.41.01", 2, "Comprising in the same housing at least a central processing unit"),
        row("8471.41.01.50", 3, "Other"),
        row("8471.49.00.00", 2, "Other, entered in the form of systems"),
        row("8471.50.01", 1, "Processing units"),
        row("8471.50.01.50", 2, "Other"),
        row("8472", 0, "Other office machines"),
    ],
    "8504": [
        row("8504", 0, "Electrical transformers, static converters and inductors; parts thereof:"),
        row("8504.40", 1, "Static converters:"),
        row("8504.40.95", 2, "Other"),
        row("", 3, "Rectifiers and rectifying apparatus:"),
        row("8504.40.95.50", 4, "Other"),
        row("", 3, "Inverters:"),
        row("8504.40.95.71", 4, "Of a capacity not exceeding 200 W"),
        row("8504.40.95.79", 4, "Other"),
        row("8504.40.95.80", 3, "Other"),
        row("8505", 0, "Electromagnets"),
    ],
}


def export(heading: str) -> list[dict]:
    if heading in ROWS:
        return ROWS[heading]
    return [row(heading, 0, f"Heading {heading} goods:"), row(f"{heading}.10.00.00", 1, "Other")]


SECTION_HTML = (
    "<div index='null' class='misc_title'>SECTION XVI</div>"
    "<div index='null' class='misc_title_desc'>MACHINERY; ELECTRICAL EQUIPMENT</div>"
    "<div index='null' class='misc_numbering'>XVI-1</div>"
    "<div index='null' class='misc_note_title'><u>Notes</u></div>"
    "<ul class='no_liststyle'>"
    "<li index='null' value='1.' class='misc_listitem '>1. Parts of machines of heading 8471"
    " are classified with them:<ul class='no_liststyle'><li index='null' value='(a)'"
    " class='misc_listitem '>(a) Parts of   subheading 8471.41;</li></ul></li>"
    "<li index='null' value='        2.' class='misc_listitem '>2. A composite machine is"
    " classified by its principal function.<div index='null' class='misc_paragraph'>Second"
    "  paragraph of &quot;<u>note</u>&quot; 2.</div></li></ul>"
    "<div index='null' class='misc_note_title'><u>Additional U.S. Note</u></div>"
    "<ul class='no_liststyle'><li index='null' value='1.' class='misc_listitem '>1. The term"
    " ?static converters? covers subheading 8504.40.</li></ul>"
)
CH84_HTML = (
    "<div index='null' class='misc_title'>CHAPTER 84</div>"
    "<div index='null' class='misc_title_desc'>MACHINERY AND</div>"
    "<div index='null' class='misc_title_desc'>APPLIANCES; PARTS THEREOF</div>"
    "<div index='null' class='misc_numbering'>XVI</div>"
    "<div index='null' class='misc_numbering'>84-1</div>"
    "<div index='null' class='misc_note_title'><u>Notes</u></div>"
    "<ul class='no_liststyle'><li index='null' value='1.' class='misc_listitem '>1. Heading"
    " 8471 covers machines; heading 8472 does not.</li></ul>"
    "<div index='null' class='misc_note_title'>  <u>   Subheading Notes</u></div>"
    "<ul class='no_liststyle'><li index='null' value='1.' class='misc_listitem '>1. For"
    " subheading 8471.49, the term systems means machines.</li></ul>"
)
CH85_HTML = (
    "<div index='null' class='misc_title'>CHAPTER 85</div>"
    "<div index='null' class='misc_title_desc'>ELECTRICAL MACHINERY; PARTS THEREOF</div>"
    "<div index='null' class='misc_note_title'><u>Notes</u></div>"
    "<ul class='no_liststyle'><li index='null' value='1.' class='misc_listitem '>1. Headings"
    " 8501 to 8504 do not apply to goods of heading 8542.</li></ul>"
    "<div index='null' class='misc_note_title'><u>Statistical Notes</u></div>"
    "<ul class='no_liststyle'><li index='null' value='10' class='misc_listitem '>10. For"
    " statistical reporting number 8504.40.9571, capacity means output.</li></ul>"
)
NOTES = {"section/84": SECTION_HTML, "chapter/84": CH84_HTML, "chapter/85": CH85_HTML}

CURATION_TEST = {
    "_note": "test curation",
    "root": {"code": "HTS", "description": "Test schedule"},
    "chapters": [
        {"code": "84", "description": "Machinery and appliances; parts thereof", "keywords": ["m"]},
        {"code": "85", "description": "Electrical machinery; parts thereof", "keywords": ["e"]},
    ],
    "nodes": {
        "8471.30.0100": {
            "keywords": ["laptop"],
            "notes": "Must be portable.",
            "constraints": {"portable": {"equals": True}},
        },
        "8471/1": {"keywords": ["desktop"]},
    },
    "changes": [
        {
            "release": "2026HTSRev11",
            "effective": "2026-07-01",
            "removed": [
                {
                    "code": "8504.40.9570",
                    "description": "Inverters",
                    "parent": "8504.40.95",
                    "before": "8504.40.95/2",
                }
            ],
            "added": ["8504.40.95/2"],
            "evidence": [],
        }
    ],
}


class FakeUsitc:
    """Answers the USITC REST paths fetch uses; records every call."""

    def __init__(self, releases=("2026HTSRev21", "2026HTSRev21"), notes=None):
        self.releases, self.notes, self.calls = list(releases), dict(notes or NOTES), []

    def __call__(self, method, url, body, headers, timeout):
        self.calls.append((method, url, dict(headers), timeout))
        parsed = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(parsed.query)
        path = parsed.path.rsplit("/", 1)[1]
        if path == "currentRelease":
            name = self.releases.pop(0)
            return json.dumps(
                {"name": name, "description": "x", "title": "Revision 21 (2026)"}
            ).encode()
        if path == "releaseDetails":
            return json.dumps(
                {"reldetail": {"name": q["release"][0], "releaseStartDate": "10/09/2026"}}
            ).encode()
        if path == "exportList":
            assert q["format"] == ["JSON"] and q["styles"] == ["false"]
            return json.dumps(export(q["from"][0])).encode()
        kind = {"getSectionNotes": "section", "getChapterNotes": "chapter"}[path]
        return self.notes[f"{kind}/{q['doc'][0]}"].encode("latin-1")


def client(fake=None, **kw) -> Usitc:
    return Usitc(transport=fake or FakeUsitc(), sleep=lambda s: None, **kw)


@pytest.fixture
def snapshot() -> dict:
    return fetch(client())


@pytest.fixture
def tree(snapshot) -> dict:
    return build(snapshot, CURATION_TEST)


def nodes(tree: dict) -> dict[str, dict]:
    out = {}

    def walk(n):
        out[n["code"]] = n
        for c in n.get("children", []):
            walk(c)

    walk(tree["root"])
    return out


def ruling(code: str, day: str = "2026-08-01", number: str = "N300001") -> Ruling:
    return Ruling(
        ruling=number,
        date=day,
        hts_code=code,
        subject="The tariff classification of a test article",
        description="A test article.",
        source_url=f"https://rulings.cbp.gov/ruling/{number}",
        text_sha256="0" * 64,
    )


# ------------------------------------------------------------------ codes and rows


@pytest.mark.parametrize(
    "htsno, code",
    [
        ("8471", "8471"),
        ("8504.40", "8504.40"),
        ("8471.41.01", "8471.41.01"),
        ("8471.30.01.00", "8471.30.0100"),
        ("8471.30.0100", "8471.30.0100"),
    ],
)
def test_code_form(htsno, code):
    assert code_form(htsno) == code


@pytest.mark.parametrize("htsno", ["84", "8471.3", "8471.30.01.0", "84a1", "8471.30.01.00.1"])
def test_code_form_rejects(htsno):
    with pytest.raises(HtsError, match="not an HTS number"):
        code_form(htsno)


def test_heading_rows_stop_at_next_heading_and_drop_rate_columns():
    rows = heading_rows(ROWS["8471"], "8471")
    assert [r["htsno"] for r in rows][-1] == "8471.50.01.50"
    assert rows[2] == {
        "htsno": "",
        "indent": 1,
        "description": "Other automatic data processing machines:",
    }
    assert all(set(r) == {"htsno", "indent", "description"} for r in rows)


def test_heading_rows_need_the_heading_row():
    with pytest.raises(HtsError, match="no row 8473"):
        heading_rows(ROWS["8471"], "8473")


def test_heading_rows_reject_bad_indent():
    bad = [row("8471", 0, "x"), {**row("8471.30.01.00", 1, "y"), "indent": "one"}]
    with pytest.raises(HtsError, match="indent"):
        heading_rows(bad, "8471")


# ------------------------------------------------------------------ fetch


def test_fetch_is_polite_and_reads_every_heading():
    fake, pauses = FakeUsitc(), []
    api = Usitc(transport=fake, sleep=pauses.append)
    snap = fetch(api)
    assert len(fake.calls) == api.requests == 13
    assert pauses == [1.0] * 12
    assert all(c[0] == "GET" and c[3] == 30.0 for c in fake.calls)
    assert all("read-only" in c[2]["User-Agent"] for c in fake.calls)
    assert sorted(snap["headings"]) == sorted(hts.HEADINGS)
    assert snap["release"] == {
        "name": "2026HTSRev21",
        "title": "Revision 21 (2026)",
        "start": "2026-10-09",
    }
    assert snap["sections"] == {"XVI": ["84", "85"]}
    assert set(snap["notes_html"]) == {"XVI", "84", "85"}


def test_fetch_refuses_a_release_change():
    api = client(FakeUsitc(releases=("2026HTSRev21", "2026HTSRev22")))
    with pytest.raises(HtsError, match="release changed"):
        fetch(api)


def test_request_cap():
    with pytest.raises(HtsError, match="request cap"):
        fetch(client(max_requests=5))


def test_notes_must_be_utf8():
    fake = FakeUsitc(notes={**NOTES, "chapter/85": CH85_HTML.replace("ELECTRICAL", "ÉLECTRICAL")})
    with pytest.raises(HtsError, match="not UTF-8"):
        fetch(client(fake))


def test_wrong_document_refused(snapshot):
    snapshot["notes_html"]["85"] = CH84_HTML
    with pytest.raises(HtsError, match="CHAPTER 85"):
        build(snapshot, CURATION_TEST)


def test_network_error_writes_nothing(monkeypatch, tmp_path, capsys):
    def boom(*a):
        raise BackendTimeout("timed out after 30.0s")

    monkeypatch.setattr(hts, "Usitc", lambda: Usitc(transport=boom, sleep=lambda s: None))
    out = tmp_path / "snap.json"
    assert main(["fetch", "--out", str(out)]) == 2
    assert "USITC request failed" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_fetch_cli_writes_a_stable_snapshot(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(hts, "Usitc", lambda: client())
    out = tmp_path / "snap.json"
    assert main(["fetch", "--out", str(out)]) == 0
    first = out.read_bytes()
    assert main(["fetch", "--out", str(out)]) == 0
    assert out.read_bytes() == first
    assert hashlib.sha256(first).hexdigest() in capsys.readouterr().out
    assert b'"general"' not in first and b"35%" not in first


# ------------------------------------------------------------------ notes


def test_parse_notes_ids_text_and_title():
    title, desc, notes = parse_notes(SECTION_HTML, "XVI")
    assert (title, desc) == ("SECTION XVI", "MACHINERY; ELECTRICAL EQUIPMENT")
    assert notes == [
        (
            "XVI-1",
            "1. Parts of machines of heading 8471 are classified with them: (a) Parts of "
            "subheading 8471.41;",
        ),
        (
            "XVI-2",
            "2. A composite machine is classified by its principal function. Second paragraph "
            'of "note" 2.',
        ),
        ("XVI-US1", "1. The term ?static converters? covers subheading 8504.40."),
    ]


def test_parse_notes_group_prefixes():
    assert [i for i, _ in parse_notes(CH84_HTML, "84")[2]] == ["84-1", "84-S1"]
    assert [i for i, _ in parse_notes(CH85_HTML, "85")[2]] == ["85-1", "85-ST10"]


@pytest.mark.parametrize(
    "html, message",
    [
        (CH84_HTML.replace("Subheading Notes", "Other Notes"), "unknown note title"),
        (CH84_HTML.replace("Subheading Notes", "Notes"), "duplicate note 84-1"),
        (CH84_HTML.replace("value='1.'", "value='(a)'", 1), "note number"),
        (CH84_HTML + "<div index='null' class='misc_paragraph'>loose text</div>", "outside"),
        ("<ul><li value='1.'>1. early</li></ul>" + CH84_HTML, "before a note title"),
    ],
)
def test_parse_notes_rejects(html, message):
    with pytest.raises(HtsError, match=message):
        parse_notes(html, "84")


# ------------------------------------------------------------------ build


def test_build_hierarchy_codes_and_groups(tree):
    by = nodes(tree)
    assert [c["code"] for c in tree["root"]["children"]] == ["84", "85"]
    assert [c["code"] for c in by["8471"]["children"]] == [
        "8471.30.0100",
        "8471/1",
        "8471.50.01",
    ]
    assert by["8471/1"]["description"] == "Other automatic data processing machines"
    assert [c["code"] for c in by["8471/1"]["children"]] == ["8471.41.01", "8471.49.0000"]
    assert [c["code"] for c in by["8504.40.95/1"]["children"]] == ["8504.40.9550"]
    assert by["8471"]["description"] == "Automatic data processing machines and units thereof"
    assert by["84"]["description"] == "Machinery and appliances; parts thereof"
    assert "general" not in to_json(tree) and "35%" not in to_json(tree)


def test_build_is_byte_identical(snapshot):
    a = to_json(build(snapshot, CURATION_TEST))
    b = to_json(build(json.loads(to_json(snapshot)), json.loads(json.dumps(CURATION_TEST))))
    assert a == b
    tree = json.loads(a)
    assert tree["release"]["name"] == "2026HTSRev21"
    assert len(tree["snapshot_sha256"]) == len(tree["curation_sha256"]) == 64


def test_curation_is_applied(tree):
    by = nodes(tree)
    assert by["8471.30.0100"]["keywords"] == ["laptop"]
    assert by["8471.30.0100"]["notes"] == "Must be portable."
    assert by["8471.30.0100"]["constraints"] == {"portable": {"equals": True}}
    assert by["8471/1"]["keywords"] == ["desktop"]
    assert by["84"]["keywords"] == ["m"]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"nodes": {"8471.99.0000": {"keywords": ["x"]}}}, "not in the tree"),
        ({"nodes": {"8471": {"rate": "Free"}}}, "fields"),
        ({"chapters": CURATION_TEST["chapters"][:1]}, "chapter 85"),
        (
            {
                "chapters": [{**CURATION_TEST["chapters"][0], "description": "Machines"}]
                + CURATION_TEST["chapters"][1:]
            },
            "title",
        ),
    ],
)
def test_bad_curation_raises(snapshot, change, message):
    with pytest.raises(HtsError, match=message):
        build(snapshot, {**CURATION_TEST, **change})


def test_change_record_dates_and_placement(tree):
    by = nodes(tree)
    assert [c["code"] for c in by["8504.40.95"]["children"]] == [
        "8504.40.95/1",
        "8504.40.9570",
        "8504.40.95/2",
        "8504.40.9580",
    ]
    assert by["8504.40.9570"] == {
        "code": "8504.40.9570",
        "description": "Inverters",
        "valid_to": "2026-06-30",
    }
    for code in ("8504.40.95/2", "8504.40.9571", "8504.40.9579"):
        assert by[code]["valid_from"] == "2026-07-01"
    assert "valid_from" not in by["8504.40.9580"]


def _change(**kw) -> dict:
    change = json.loads(json.dumps(CURATION_TEST["changes"][0]))
    change.update(kw)
    return {**CURATION_TEST, "changes": [change]}


@pytest.mark.parametrize(
    "curation, message",
    [
        (_change(added=["8504.40.95/3"]), "added 8504.40.95/3"),
        (
            _change(removed=[{"code": "8504.40.9580", "description": "x", "parent": "8504.40.95"}]),
            "still in 2026HTSRev21",
        ),
        (
            _change(removed=[{"code": "8504.40.9570", "description": "x", "parent": "8504.41"}]),
            "parent 8504.41",
        ),
        (
            _change(
                removed=[
                    {
                        "code": "8504.40.9570",
                        "description": "x",
                        "parent": "8504.40.95",
                        "before": "8504.40.9571",
                    }
                ]
            ),
            "before 8504.40.9571",
        ),
        (_change(effective="2026-10-10"), "after the snapshot"),
    ],
)
def test_bad_change_record_raises(snapshot, curation, message):
    with pytest.raises(HtsError, match=message):
        build(snapshot, curation)


def test_notes_are_linked_by_mention(tree):
    by = nodes(tree)
    assert list(tree["legal_notes"]) == [
        "XVI-1",
        "XVI-2",
        "XVI-US1",
        "84-1",
        "84-S1",
        "85-1",
        "85-ST10",
    ]
    assert by["8471"]["legal_notes"] == ["XVI-1", "84-1"]
    assert by["8471.41.01"]["legal_notes"] == ["XVI-1"]
    assert by["8471.49.0000"]["legal_notes"] == ["84-S1"]
    assert by["8504.40"]["legal_notes"] == ["XVI-US1"]
    assert by["8504"]["legal_notes"] == ["85-1"]
    assert by["8504.40.9571"]["legal_notes"] == ["85-ST10"]
    assert by["84"]["legal_notes"] == ["XVI-1", "XVI-2", "XVI-US1", "84-1", "84-S1"]
    assert by["85"]["legal_notes"] == ["XVI-1", "XVI-2", "XVI-US1", "85-1", "85-ST10"]
    assert "legal_notes" not in by["8471.30.0100"]


def test_built_tree_loads_and_searches_by_date(tmp_path, tree):
    path = tmp_path / "tree.json"
    path.write_text(to_json(tree))
    root = load_tree(path)
    assert load_legal_notes(path)["84-S1"].startswith("1. For subheading 8471.49")
    facts = ProductFacts(
        "Electrical static converters: inverters of a capacity not exceeding 200 W"
    )
    before = search(root, facts, beam=4, max_candidates=10, as_of=dt.date(2026, 6, 30))
    after = search(root, facts, beam=4, max_candidates=10, as_of=dt.date(2026, 7, 1))
    assert "8504.40.9570" in [c.code for c in before.candidates]
    assert ("8504.40.95/2", "not in force on 2026-06-30") in before.rejected
    assert "8504.40.9570" not in [c.code for c in after.candidates]
    assert ("8504.40.9570", "not in force on 2026-07-01") in after.rejected


# ------------------------------------------------------------------ structure and gate


def _root(tree: dict) -> Node:
    return Node.from_json(tree["root"])


def test_built_tree_has_no_structural_errors(tree):
    assert tree_errors(_root(tree), tree["legal_notes"]) == []


@pytest.mark.parametrize(
    "edit, message",
    [
        (
            lambda by: by["8471/1"]["children"].append(
                {"code": "8471.30.0100", "description": "x"}
            ),
            "duplicate code 8471.30.0100",
        ),
        (lambda by: by["8471.50.01"].pop("children"), "leaf 8471.50.01"),
        (
            lambda by: by["8471.50.01"]["children"].append(
                {"code": "8473.30.5100", "description": "x"}
            ),
            "8473.30.5100 is not inside 8471.50.01",
        ),
        (lambda by: by["8471"].update(legal_notes=["84-9"]), "unknown note 84-9"),
        (
            lambda by: by["8471.50.0150"].update(valid_from="2026-07-01", valid_to="2026-06-30"),
            "valid_from after valid_to",
        ),
        (lambda by: by["8471/1"].update(code="8471-1"), "bad code 8471-1"),
    ],
)
def test_tree_errors(tree, edit, message):
    edit(nodes(tree))
    errors = tree_errors(_root(tree), tree["legal_notes"])
    assert any(message in e for e in errors), errors


def test_check_counts_and_reasons(tree):
    root = _root(tree)
    records = [
        ruling("8471.50.0150", number="N300001"),
        ruling("8504.40.9570", "2025-06-02", "N300002"),
        ruling("8504.40.9570", "2026-08-01", "N300003"),
        ruling("8504.40.9571", "2026-06-30", "N300004"),
        ruling("8471.41.0100", number="N300005"),
        ruling("8471.30.0100", number="N300006"),
    ]
    summary, errors = check(root, tree["legal_notes"], records)
    assert summary == {"rulings": 6, "codes": 5, "codes_in_tree": 4, "in_force": 3}
    assert errors == [
        "N300003: 8504.40.9570 is not in force on 2026-08-01 (8504.40.9570)",
        "N300004: 8504.40.9571 is not in force on 2026-06-30 (8504.40.95/2, 8504.40.9571)",
        "N300005: 8471.41.0100 is not in the tree",
    ]


def test_check_rejects_a_non_leaf(tree):
    nodes(tree)["8471.50.0150"]["children"] = [
        {"code": "8471.50.0150/1", "description": "x", "children": []}
    ]
    _, errors = check(_root(tree), tree["legal_notes"], [ruling("8471.50.0150")])
    assert "N300001: 8471.50.0150 is not a leaf" in errors


def test_cli_build_and_check(monkeypatch, tmp_path, snapshot, capsys):
    snap, cur, out = tmp_path / "snap.json", tmp_path / "cur.json", tmp_path / "tree.json"
    snap.write_text(to_json(snapshot))
    cur.write_text(json.dumps(CURATION_TEST))
    assert main(["build", "--snapshot", str(snap), "--curation", str(cur), "--out", str(out)]) == 0
    assert hashlib.sha256(out.read_bytes()).hexdigest() in capsys.readouterr().out
    rows = [ruling("8471.50.0150", number=f"N3{i:05d}") for i in range(60)]
    monkeypatch.setattr(hts, "load_rulings", lambda p: (rows, []))
    check_args = ["check", "--tree", str(out), "--rulings", str(tmp_path / "r.jsonl")]
    assert main(check_args) == 0
    text = capsys.readouterr().out
    assert "codes in the tree: 1/1" in text and "tree: OK" in text
    rows[0] = ruling("8471.99.0000", number="N300000")
    assert main(check_args) == 1
    text = capsys.readouterr().out
    assert "N300000: 8471.99.0000 is not in the tree" in text and "tree: 1 errors" in text


@pytest.mark.parametrize(
    "day, ok",
    [("2026-06-30", False), ("2026-07-01", True), ("2026-09-30", True), ("2026-10-01", False)],
)
def test_node_in_force_bounds_are_inclusive(day, ok):
    node = Node.from_json(
        {"code": "x", "description": "x", "valid_from": "2026-07-01", "valid_to": "2026-09-30"}
    )
    assert node.in_force(dt.date.fromisoformat(day)) is ok
    assert Node.from_json({"code": "x", "description": "x"}).in_force(dt.date(1900, 1, 1))


def test_cli_missing_file_exit_2(tmp_path, capsys):
    args = ["build", "--snapshot", str(tmp_path / "none.json"), "--curation", str(CURATION)]
    assert main(args + ["--out", str(tmp_path / "t.json")]) == 2
    assert "missing" in capsys.readouterr().out


# ------------------------------------------------------------------ committed data


def test_committed_tree_matches_fresh_build():
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    curation = json.loads(CURATION.read_text(encoding="utf-8"))
    assert to_json(build(snapshot, curation)) == TREE.read_text(encoding="utf-8")


def test_committed_snapshot_is_canonical_and_rate_free():
    text = SNAPSHOT.read_text(encoding="utf-8")
    assert to_json(json.loads(text)) == text
    snapshot = json.loads(text)
    assert sorted(snapshot["headings"]) == sorted(hts.HEADINGS)
    assert all(
        set(r) == {"htsno", "indent", "description"}
        for rows in snapshot["headings"].values()
        for r in rows
    )


def test_every_ruling_code_is_a_leaf_in_force_on_its_date():
    records, errors = load_rulings(RULINGS)
    assert errors == []
    summary, errors = check(load_tree(TREE), load_legal_notes(TREE), records)
    assert errors == []
    assert summary == {"rulings": 83, "codes": 36, "codes_in_tree": 36, "in_force": 83}


def test_committed_inverters_change():
    by = {}

    def walk(n):
        by[n.code] = n
        for c in n.children:
            walk(c)

    walk(load_tree(TREE))
    old, new = by["8504.40.9570"], by["8504.40.9571"]
    assert (old.description, old.valid_to, old.valid_from) == (
        "Inverters",
        dt.date(2026, 6, 30),
        None,
    )
    assert new.valid_from == dt.date(2026, 7, 1)
    assert old.in_force(dt.date(2025, 10, 6)) and not old.in_force(dt.date(2026, 7, 1))


def test_committed_tree_keeps_the_starter_curation():
    by = {}

    def walk(n):
        by[n.code] = n
        for c in n.children:
            walk(c)

    walk(load_tree(TREE))
    assert by["8471.30.0100"].constraints["unit_weight_kg"] == {"max": 10}
    assert by["8471.50.0110"].constraints == {"has_crt": {"equals": True}}
    assert by["8471.49.0000"].constraints == {"presented_as_system": {"equals": True}}
    assert "server" in by["8471.50.0150"].keywords
