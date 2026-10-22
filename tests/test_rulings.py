"""CBP rulings test set: excerpt rule, leak and privacy checks, polite collect, check, sample
and hand check. All offline: CROSS answers are synthetic, with invented names."""

import csv
import hashlib
import json
import random
import urllib.parse
from pathlib import Path

import pytest

from freight_exceptions import rulings
from freight_exceptions.modelio import BackendTimeout
from freight_exceptions.rulings import (
    HAND_COLUMNS,
    Cross,
    Ruling,
    RulingsError,
    code_leak,
    collect,
    excerpt,
    hand_check,
    load,
    main,
    meta_reason,
    sample,
    surname,
    text_problem,
    to_jsonl,
    write_sample,
)

ROOT = Path(__file__).resolve().parent.parent
COMMITTED = ROOT / "data" / "rulings" / "cbp_v1.jsonl"
COMMITTED_REPORT = ROOT / "data" / "rulings" / "cbp_v1_collect.json"
PRODUCT = (
    "The merchandise under consideration is a rack-mounted server with two processors, "
    "512 GB of memory and four storage drives. It is imported without a keyboard or display."
)


def ruling_text(number: str, code: str, product: str = PRODUCT, name: str = "Example") -> str:
    return (
        f"\f{number}\r\rMay 4, 2026\r\rCATEGORY:\tClassification\r\rTARIFF NO.: {code}\r\r"
        f"Jane {name}\rExample Imports LLC\r1 Example Road\rExampletown, ZZ 00000\r\r"
        f"RE:\tThe tariff classification of a server from Exampleland\r\r"
        f"Dear Ms. {name}:\r\r"
        "In your letter dated April 1, 2026, you requested a tariff classification ruling.\r\r"
        f"{product}\r\r"
        f"The applicable subheading for the server will be {code}, HTSUS, which provides "
        "for automatic data processing machines. The general rate of duty will be Free.\r\r"
        "If you have any questions regarding the ruling, contact the specialist at "
        "specialist@example.gov.\r\rSincerely,\r\rExample Director"
    )


def meta(number: str, day: str, tariffs: str, **kw) -> dict:
    m = {
        "rulingNumber": number,
        "rulingDate": f"{day}T00:00:00",
        "collection": "ny",
        "categories": "Classification",
        "tariffs": tariffs,
        "revokedBy": [],
        "modifiedBy": [],
        "operationallyRevoked": False,
        "subject": "The tariff classification of a server from Exampleland",
    }
    m.update(kw)
    return m


class FakeCross:
    """Answers CROSS search and ruling requests from dicts; records every call."""

    def __init__(self, searches: dict[str, list[list[dict]]], texts: dict[str, str]):
        self.searches, self.texts, self.calls = searches, texts, []

    def __call__(self, method, url, body, headers, timeout):
        self.calls.append((method, url, dict(headers)))
        parsed = urllib.parse.urlparse(url)
        if parsed.path.endswith("/search"):
            q = urllib.parse.parse_qs(parsed.query)
            pages = self.searches.get(q["term"][0].rstrip("*"), [])
            page = int(q["page"][0])
            hits = pages[page - 1] if page <= len(pages) else []
            return json.dumps({"rulings": hits, "totalHits": 0}).encode()
        number = parsed.path.rsplit("/", 1)[1]
        return json.dumps({"rulingNumber": number, "text": self.texts[number]}).encode()


def record(number: str = "N300001", code: str = "8471.50.0150", **kw) -> Ruling:
    fields = {
        "ruling": number,
        "date": "2026-05-04",
        "hts_code": code,
        "subject": "The tariff classification of a server from Exampleland",
        "description": PRODUCT,
        "source_url": f"https://rulings.cbp.gov/ruling/{number}",
        "text_sha256": "0" * 64,
    }
    fields.update(kw)
    return Ruling(**fields)


def write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


@pytest.fixture
def records() -> list[Ruling]:
    return [record(f"N3{i:05d}") for i in range(60)]


@pytest.fixture
def data_file(tmp_path, records) -> Path:
    path = tmp_path / "cbp.jsonl"
    path.write_text(to_jsonl(records))
    return path


# ------------------------------------------------------------------ excerpt


def test_excerpt_skips_procedure_and_stops_before_classification():
    desc, reason = excerpt(ruling_text("N300001", "8471.50.0150"))
    assert reason == ""
    assert desc == PRODUCT


def test_excerpt_is_verbatim_with_whitespace_collapsed():
    product = (
        "The item is a\r\rlaptop  stand.\tIt holds one portable computer at a fixed angle of use."
    )
    desc, _ = excerpt(ruling_text("N300001", "8473.30.5100", product))
    assert (
        desc
        == "The item is a laptop stand. It holds one portable computer at a fixed angle of use."
    )


def test_excerpt_finds_run_together_salutation():
    text = "N300002May 4, 2026TARIFF NO.: 8544.42.9090ExampleRE: a cableDear Mr. Roe:In your letter dated May 1, 2026, you requested a ruling.The item under consideration is a power cable fitted with connectors at both ends.The applicable subheading will be 8544.42.9090."
    desc, reason = excerpt(text)
    assert reason == ""
    assert (
        desc == "The item under consideration is a power cable fitted with connectors at both ends."
    )
    assert surname(text) == "Roe"


def test_excerpt_skips_corrections_samples_and_initials():
    text = (
        "Dear Ms. Roe:\r\rThis replaces Ruling Number N300001, dated May 1, 2026, which contained a "
        "clerical error.  The number of drives was noted incorrectly.  A complete corrected ruling "
        "follows.\r\rIn your letter dated April 1, 2026, you requested a ruling on behalf of your "
        "client, R.A.Example Industries Inc.The sample you submitted will be returned to you as "
        f"requested.\r\r{PRODUCT}\r\rThe applicable subheading will be 8471.50.0150, HTSUS."
    )
    assert excerpt(text) == (PRODUCT, "")


@pytest.mark.parametrize(
    "text, reason",
    [
        ("TARIFF NO.: 8471.50.0150 The item is a server.", "no_salutation"),
        (
            "Dear Ms. Roe: In your letter you asked. The applicable subheading is X.",
            "no_description",
        ),
    ],
)
def test_excerpt_skip_reasons(text, reason):
    assert excerpt(text) == (None, reason)


# ------------------------------------------------------------------ leaks and privacy


@pytest.mark.parametrize(
    "text, leaks",
    [
        ("A server, see 8471.50 for details.", True),  # any dotted code
        ("Parts for 8517.62 apparatus.", True),  # a dotted code of another heading
        ("A unit of heading 8471 kind.", True),  # own heading, whole word
        ("Listed as 847150 by the seller.", True),  # own subheading without dots
        ("Listed as 84715001 by the seller.", True),  # own 8-digit line without dots
        ("Listed as 8471500150 by the seller.", True),  # full code without dots
        ("Part number 84711-B for the frame.", False),  # not a whole word
        ("Model A8471 enclosure.", False),  # not a whole word
        ("Fits model 8473 cases.", False),  # another heading, no dots
        ("A server with two processors.", False),
    ],
)
def test_code_leak(text, leaks):
    assert code_leak(text, "8471.50.0150") is leaks


@pytest.mark.parametrize(
    "description, reason",
    [
        (PRODUCT + " Contact sales@example.com.", "contact_data"),
        (PRODUCT + " See www.example.com.", "contact_data"),
        (PRODUCT + " Call 555-123-4567.", "contact_data"),
        (PRODUCT + " Mr. Example designed it.", "contact_data"),
        (PRODUCT + " Designed by the Roe family.", "addressee_name"),
        (
            PRODUCT + " A transmissionspecifPhilips hubThe unit heYou ventilators.Th end.",
            "garbled_text",
        ),
        (PRODUCT + " Sold as PowerEdge with AirVision and HumanWare.", ""),  # 3 brand names
        ("A server.", "too_short"),
        ("A server. " * 300, "too_long"),
        (PRODUCT, ""),
    ],
)
def test_text_problem(description, reason):
    assert (
        text_problem(description, "The tariff classification of a server", "8471.50.0150", "Roe")
        == reason
    )


def test_subject_leak_counts():
    assert (
        text_problem(PRODUCT, "Classification of 8471.50.0150 servers", "8471.50.0150", None)
        == "code_leak"
    )


# ------------------------------------------------------------------ CROSS metadata


@pytest.mark.parametrize(
    "kw, reason",
    [
        ({}, ""),
        ({"rulingNumber": "H300001"}, "not_ny_number"),
        ({"collection": "hq"}, "not_ny_collection"),
        ({"rulingDate": "2021-12-31T00:00:00"}, "outside_window"),
        ({"rulingDate": "2026-10-01T00:00:00"}, "outside_window"),
        ({"categories": "Origin"}, "not_classification"),
        ({"categories": None}, "not_classification"),
        ({"revokedBy": ["N399999"]}, "revoked_or_modified"),
        ({"modifiedBy": ["N399999"]}, "revoked_or_modified"),
        ({"operationallyRevoked": True}, "revoked_or_modified"),
        ({"tariffs": "8471.50.0150, 8471.41.0150"}, "not_one_code"),
        ({"tariffs": "9903.88.03"}, "not_one_code"),
        ({"tariffs": "8473.30.5100"}, "other_heading"),
        ({"tariffs": "8471.50.01"}, "not_10_digits"),
        ({"tariffs": "8471.50.0150; 9903.88.03; 9817.00.96"}, ""),  # Ch. 98/99 ignored
    ],
)
def test_meta_reason(kw, reason):
    assert meta_reason(meta("N300001", "2026-05-04", "8471.50.0150") | kw, "8471") == reason


# ------------------------------------------------------------------ collect


def small_world(monkeypatch):
    monkeypatch.setattr(rulings, "HEADINGS", ("8471", "8517"))
    monkeypatch.setattr(rulings, "QUOTA", 2)
    monkeypatch.setattr(rulings, "PAGE_SIZE", 3)
    s71 = [
        [
            meta("N300005", "2026-06-01", "8471.50.0150"),
            meta("N300004", "2026-05-01", "8517.62.0090"),  # full-text hit, other heading
            meta("N300003", "2026-04-01", "8471.30.0100"),
        ],
        [
            meta("N300002", "2026-03-01", "8471.41.0150"),
            meta("N300001", "2021-01-01", "8471.50.0150"),  # before the window: last page
            meta("N300000", "2020-01-01", "8471.50.0150"),
        ],
        [meta("N299999", "2019-01-01", "8471.50.0150")],  # never requested
    ]
    s17 = [
        [
            meta("N300004", "2026-05-01", "8517.62.0090"),
            meta("N300006", "2026-02-01", "8517.62.0090"),
        ]
    ]
    texts = {
        "N300005": ruling_text("N300005", "8471.50.0150", PRODUCT + " It is sold as 847150 kit."),
        "N300003": ruling_text("N300003", "8471.30.0100"),
        "N300002": ruling_text("N300002", "8471.41.0150"),
        "N300004": ruling_text("N300004", "8517.62.0090"),
        "N300006": ruling_text("N300006", "8517.62.0090", name="Roe").replace(
            PRODUCT, PRODUCT + " Roe tested it."
        ),
    }
    return FakeCross({"8471": s71, "8517": s17}, texts)


def test_collect_quota_newest_first_and_skip_counts(monkeypatch):
    fake = small_world(monkeypatch)
    sleeps = []
    records, report = collect(Cross(transport=fake, sleep=sleeps.append))
    assert [r.ruling for r in records] == ["N300002", "N300003", "N300004"]
    assert {r.ruling: r.hts_code for r in records}["N300004"] == "8517.62.0090"
    h71, h17 = report["headings"]["8471"], report["headings"]["8517"]
    assert (h71["search_pages"], h71["candidates"], h71["fetched"], h71["kept"]) == (2, 3, 3, 2)
    assert h71["filtered"] == {"other_heading": 1, "outside_window": 2}
    assert h71["skipped"] == {"code_leak": 1}
    assert h17["skipped"] == {"addressee_name": 1}
    assert report["dropped_for_code_leak"] == 1
    assert report["requests"] == len(fake.calls) == (2 + 3) + (1 + 2)  # searches + rulings
    assert sleeps == [rulings.PAUSE_S] * (len(fake.calls) - 1)
    assert all(m == "GET" and "User-Agent" in h for m, _, h in fake.calls)
    assert all("term=8471%2A" in u for _, u, _ in fake.calls[:2])
    r = records[0]
    assert r.source_url == "https://rulings.cbp.gov/ruling/N300002"
    assert r.text_sha256 == hashlib.sha256(fake.texts["N300002"].encode()).hexdigest()
    assert "Example" not in r.description and "@" not in r.description


@pytest.mark.parametrize("order", [("8473", "8471"), ("8471", "8473")])
def test_correction_supersedes_older_ruling(monkeypatch, order):
    monkeypatch.setattr(rulings, "HEADINGS", order)
    searches = {
        "8473": [[meta("N300009", "2026-06-01", "8473.30.5100")]],
        "8471": [[meta("N300007", "2026-04-01", "8471.50.0150")]],
    }
    fix = ruling_text("N300009", "8473.30.5100").replace(
        "In your letter",
        "This replaces Ruling Number N300007, which contained a clerical error. In your letter",
    )
    texts = {"N300009": fix, "N300007": ruling_text("N300007", "8471.50.0150")}
    records, report = collect(Cross(transport=FakeCross(searches, texts), sleep=lambda s: None))
    assert [r.ruling for r in records] == ["N300009"]
    assert report["headings"]["8471"]["kept"] == 0
    assert report["headings"]["8471"]["skipped"] == {"superseded": 1}
    assert report["skipped"] == {"superseded": 1}


def test_collect_is_byte_identical(monkeypatch):
    out = []
    for _ in range(2):
        records, report = collect(Cross(transport=small_world(monkeypatch), sleep=lambda s: None))
        out.append((to_jsonl(records), json.dumps(report, sort_keys=True)))
    assert out[0] == out[1]
    assert json.loads(out[0][1])["jsonl_sha256"] == hashlib.sha256(out[0][0].encode()).hexdigest()


def test_request_cap(monkeypatch):
    cross = Cross(transport=small_world(monkeypatch), sleep=lambda s: None, max_requests=2)
    with pytest.raises(RulingsError, match="request cap"):
        collect(cross)


def test_wrong_ruling_answer_raises():
    cross = Cross(
        transport=lambda *a: b'{"rulingNumber": "N111111", "text": ""}', sleep=lambda s: None
    )
    with pytest.raises(RulingsError, match="asked for N300001"):
        cross.ruling("N300001")


def test_network_error_writes_nothing(monkeypatch, tmp_path, capsys):
    def boom(*a):
        raise BackendTimeout("timed out after 30.0s")

    monkeypatch.setattr(rulings, "Cross", lambda: Cross(transport=boom, sleep=lambda s: None))
    out = tmp_path / "cbp.jsonl"
    assert main(["collect", "--out", str(out)]) == 2
    assert "CROSS request failed" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_collect_cli_writes_data_and_report(monkeypatch, tmp_path, capsys):
    fake = small_world(monkeypatch)
    monkeypatch.setattr(rulings, "Cross", lambda: Cross(transport=fake, sleep=lambda s: None))
    out = tmp_path / "cbp.jsonl"
    assert main(["collect", "--out", str(out)]) == 0
    report = json.loads((tmp_path / "cbp_collect.json").read_text())
    assert report["jsonl_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert "dropped for code leaks: 1" in capsys.readouterr().out


# ------------------------------------------------------------------ check


def test_load_accepts_valid_data(data_file, records):
    loaded, errors = load(data_file)
    assert errors == []
    assert loaded == records


@pytest.mark.parametrize(
    "change, message",
    [
        ({"source_url": None}, "source_url"),  # missing link
        ({"source_url": "https://rulings.cbp.gov/ruling/N999999"}, "source_url must be"),
        ({"source_url": "https://example.com/N300000"}, "source_url must be"),
        ({"hts_code": "9903.88.0300"}, "Chapter 98 or 99"),
        ({"hts_code": "3926.90.9989"}, "not in headings"),
        ({"hts_code": "8471.50.01"}, "hts_code"),
        ({"description": PRODUCT + " Sold as 8471500150."}, "code_leak"),
        ({"description": PRODUCT + " Heading 8471 unit."}, "code_leak"),
        ({"subject": "The classification of 847150 units"}, "code_leak"),
        ({"description": PRODUCT + " Write to a@b.com."}, "contact_data"),
        ({"date": "2021-06-01"}, "outside"),
        ({"date": "2026-02-30"}, "not a calendar date"),
        ({"extra": "x"}, "Extra inputs"),
        ({"ruling": "HQ123456"}, "ruling"),
    ],
)
def test_load_rejects(tmp_path, records, change, message):
    rows = [r.model_dump() for r in records]
    rows[0] = rows[0] | change
    if change.get("source_url", "") is None:
        del rows[0]["source_url"]
    _, errors = load(write_jsonl(tmp_path / "bad.jsonl", rows))
    assert any(message in e and e.startswith("line 1") for e in errors), errors


def test_load_rejects_duplicates_and_counts(tmp_path, records):
    rows = [r.model_dump() for r in records]
    _, errors = load(write_jsonl(tmp_path / "dup.jsonl", rows + rows[:1]))
    assert any("line 61 N300000: duplicate ruling" in e for e in errors)
    _, errors = load(write_jsonl(tmp_path / "few.jsonl", rows[:49]))
    assert errors == ["49 rulings, need 50-100"]
    _, errors = load(
        write_jsonl(
            tmp_path / "many.jsonl", rows + [record(f"N4{i:05d}").model_dump() for i in range(41)]
        )
    )
    assert errors == ["101 rulings, need 50-100"]


def test_load_reports_bad_json_line(tmp_path, records):
    path = tmp_path / "broken.jsonl"
    path.write_text(to_jsonl(records) + "{not json\n")
    _, errors = load(path)
    assert errors[0].startswith("line 61:")


# ------------------------------------------------------------------ sample and hand check


def test_sample_is_seeded_and_order_free(records):
    picks = sample(records)
    assert len(picks) == 10
    assert picks == sample(list(reversed(records)))
    assert [p.ruling for p in picks] == sorted(p.ruling for p in picks)
    expected = random.Random(42).sample(sorted(records, key=lambda r: r.ruling), 10)
    assert {p.ruling for p in picks} == {r.ruling for r in expected}


def fill(path: Path, mark: str = "yes", day: str = "2026-10-17", rows: int = 10) -> None:
    with path.open(newline="") as f:
        table = list(csv.DictReader(f))
    for row in table[:rows]:
        row.update(description_ok=mark, code_ok="yes", checked_on=day)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HAND_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(table)


def test_write_sample_and_refuse_to_overwrite_filled(tmp_path, records):
    path = tmp_path / "hand.csv"
    write_sample(path, records)
    write_sample(path, records)  # unfilled: rewriting is fine
    assert path.read_text().splitlines()[0] == ",".join(HAND_COLUMNS)
    fill(path, rows=1)
    with pytest.raises(RulingsError, match="already filled"):
        write_sample(path, records)


def test_hand_check_states(tmp_path, records):
    path = tmp_path / "hand.csv"
    assert hand_check(path, records)[0] == 0 and "missing" in hand_check(path, records)[1][0]
    write_sample(path, records)
    assert hand_check(path, records) == (0, [])
    fill(path, rows=4)
    assert hand_check(path, records) == (4, [])
    fill(path)
    assert hand_check(path, records) == (10, [])
    fill(path, mark="no", rows=1)
    filled, errors = hand_check(path, records)
    assert filled == 10 and errors == [f"{sample(records)[0].ruling}: description_ok=no"]
    fill(path, day="17/10/2026")
    assert "checked_on must be YYYY-MM-DD" in hand_check(path, records)[1][0]


def test_hand_check_rejects_other_rulings(tmp_path, records):
    path = tmp_path / "hand.csv"
    write_sample(path, records)
    path.write_text(path.read_text().replace(sample(records)[0].ruling, "N399999"))
    assert hand_check(path, records) == (
        0,
        ["N399999: not in the data; run make rulings-sample"],
    )


def test_hand_check_needs_ten_distinct_rows(tmp_path, records):
    path = tmp_path / "hand.csv"
    write_sample(path, records)
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:-1]) + "\n")
    assert hand_check(path, records)[1] == ["need 10 distinct rulings, found 9 rows"]
    path.write_text("\n".join([*lines[:-1], lines[1]]) + "\n")
    assert hand_check(path, records)[1] == ["need 10 distinct rulings, found 10 rows"]


def test_hand_check_sample_survives_a_new_ruling(tmp_path, records):
    path = tmp_path / "hand.csv"
    write_sample(path, records)
    fill(path)
    before = [r["ruling"] for r in csv.DictReader(path.open())]
    extra = records[0].model_copy(update={"ruling": "N100000"})
    grown = [*records, extra]
    assert hand_check(path, grown) == (10, [])
    assert [r["ruling"] for r in csv.DictReader(path.open())] == before
    assert hand_check(path, records) == (10, [])


def test_check_cli_exit_codes(tmp_path, data_file, records, capsys):
    hand = tmp_path / "hand.csv"
    assert main(["check", "--data", str(data_file)]) == 0
    assert main(["check", "--data", str(data_file), "--hand-check", str(hand)]) == 1
    assert main(["sample", "--data", str(data_file), "--out", str(hand)]) == 0
    assert main(["check", "--data", str(data_file), "--hand-check", str(hand)]) == 1
    assert "hand check: 0/10 filled, pending Chetan" in capsys.readouterr().out
    fill(hand)
    assert main(["check", "--data", str(data_file), "--hand-check", str(hand)]) == 0
    out = capsys.readouterr().out
    assert "with source link: 60/60" in out and "hand check: 10/10 filled, complete" in out
    assert main(["check", "--data", str(tmp_path / "none.jsonl")]) == 2


# ------------------------------------------------------------------ committed data


def test_committed_rulings_pass_check():
    records, errors = load(COMMITTED)
    assert errors == []
    assert all(r.source_url == f"https://rulings.cbp.gov/ruling/{r.ruling}" for r in records)
    per = {h: sum(r.hts_code.startswith(h) for r in records) for h in rulings.HEADINGS}
    assert max(per.values()) <= rulings.QUOTA


def test_committed_report_matches_data():
    report = json.loads(COMMITTED_REPORT.read_text())
    assert report["jsonl_sha256"] == hashlib.sha256(COMMITTED.read_bytes()).hexdigest()
    assert report["kept"] == len(COMMITTED.read_text().splitlines())
    assert report["dropped_for_code_leak"] == report["skipped"].get("code_leak", 0)
