"""M19.2: the README's numbers, Quickstart, diagram and demo script are checked against the repo.

- Results and Limitations: every number passes the same checker as docs/results.md, carries a
  citation that docs/results.md also uses, and is a number that docs/results.md contains.
- Quickstart: the docker compose lines are lines of scripts/demo_check.sh; the cd folder is the
  repository name in the clone URL; the ports and the wait timeout match compose and the script.
- Diagram: every module named exists in src/; every solid arrow between two modules is a real import.
- docs/demo_script.md takes the case id and the action count from the seeded demo data.
No measurement is made here."""

import re
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from freight_exceptions.demo_seed import DEMO_CASES
from freight_exceptions.rates import RateTable
from freight_exceptions.workflow import Case, investigate, load_scenario, propose
from tests.test_results_doc import (
    CITATION,
    NUMBER,
    bad_numbers,
    check_line,
    ledger_rows,
    resolve,
    sections,
    strip_noise,
    tokens,
)

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
RESULTS = ROOT / "docs" / "results.md"
SCRIPT = ROOT / "scripts" / "demo_check.sh"
COMPOSE = ROOT / "docker-compose.yml"
DEMO_DOC = ROOT / "docs" / "demo_script.md"
SRC = ROOT / "src" / "freight_exceptions"
PROGRESS = ROOT / "PROGRESS.md"

CHECKED_SECTIONS = ("Results", "Limitations")


@pytest.fixture(scope="module")
def readme():
    return README.read_text()


@pytest.fixture(scope="module")
def results():
    return RESULTS.read_text()


@pytest.fixture(scope="module")
def rows():
    return ledger_rows(PROGRESS.read_text())


def numbers_of(text):
    return {t for t in tokens(strip_noise(text)) if NUMBER.fullmatch(t)}


def code_blocks(text, lang=""):
    return re.findall(rf"```{lang}\n(.*?)```", text, re.S)


# --- Results and Limitations ----------------------------------------------------------------


def check_results(readme, results, rows):
    errors = []
    parts = sections(readme)
    for name in CHECKED_SECTIONS:
        if name not in parts:
            errors.append(f"README has no section {name}")
    have = numbers_of(results)
    known = set(CITATION.findall(results))
    for name in CHECKED_SECTIONS:
        for line in parts.get(name, []):
            errors += check_line(line, rows)
            errors += [
                f"citation [{c}] is not used in docs/results.md: {line!r}"
                for c in CITATION.findall(line)
                if c not in known
            ]
            errors += [
                f"{n} is not a number of docs/results.md: {line!r}"
                for n in numbers_of(line)
                if n not in have
            ]
    table = [x for x in parts.get("Results", []) if x.startswith("| ") and "---" not in x]
    if len(table) < 5:
        errors.append(f"Results table has {len(table)} rows")
    return errors


def test_results_and_limitations_numbers_are_cited_and_in_results_md(readme, results, rows):
    assert check_results(readme, results, rows) == []


def test_results_has_a_table_row_for_each_headline(readme):
    table = "\n".join(sections(readme)["Results"])
    for word in ("extraction", "classification", "routing", "Crash", "injection", "Timed", "tests"):
        assert word in table, word


def test_a_tampered_readme_number_fails(readme, results, rows):
    assert check_results(readme.replace("0.987", "0.986", 1), results, rows)
    assert check_results(readme.replace("365 passed", "366 passed", 1), results, rows)


def test_a_dropped_readme_citation_fails(readme, results, rows):
    line = next(x for x in readme.splitlines() if "0.882" in x)
    assert check_results(readme.replace(line, CITATION.sub("", line), 1), results, rows)


def test_a_citation_not_in_results_md_fails(readme, results, rows):
    other = readme.replace(
        "[results/m08_e1.json: candidate.overall.norm_accuracy]",
        "[results/m08_e1.json: candidate.overall.box_hit_rate]",
        1,
    )
    assert check_results(other, results, rows)


def test_a_number_missing_from_results_md_fails(readme, results, rows):
    assert check_results(readme, results.replace("0.105", "0.106"), rows)


def test_every_readme_number_is_really_checked(readme, rows):
    """Change each number of each cited README line in turn: the checker must notice."""
    checked = 0
    for name in CHECKED_SECTIONS:
        for line in sections(readme)[name]:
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
    assert checked > 20


# --- Prerequisites and Quickstart -------------------------------------------------------------


def check_quickstart(readme, script_text, compose_text):
    errors = []
    parts = sections(readme)
    quick = "\n".join(parts.get("Quickstart", []))
    blocks = code_blocks(quick, "bash")
    if len(blocks) != 1:
        return [f"Quickstart has {len(blocks)} bash blocks, expected 1"]
    script_lines = {x.strip() for x in script_text.splitlines()}
    for line in blocks[0].splitlines():
        if line.startswith("docker compose") and line.strip() not in script_lines:
            errors.append(f"not a line of scripts/demo_check.sh: {line!r}")
    clone = re.search(r"git clone (\S+) && cd (\S+)", blocks[0])
    if not clone:
        errors.append("no 'git clone <url> && cd <folder>' line")
    else:
        url, folder = clone.groups()
        name = url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
        if not url.startswith("https://github.com/") or folder != name:
            errors.append(f"cd {folder} does not match the repository name in {url}")
    ui = re.search(r"DEMO_UI_PORT:-(\d+)", compose_text)
    api = re.search(r"DEMO_API_PORT:-(\d+)", compose_text)
    if f"http://127.0.0.1:{ui.group(1)}" not in quick:
        errors.append("Quickstart does not give the UI port of docker-compose.yml")
    if f"http://127.0.0.1:{api.group(1)}/docs" not in quick:
        errors.append("Quickstart does not give the API port of docker-compose.yml")
    pre = "\n".join(parts.get("Prerequisites", []))
    temporal_ui = re.search(r"TEMPORAL_UI_PORT:-(\d+)", compose_text)
    if f"http://127.0.0.1:{temporal_ui.group(1)}" not in quick:
        errors.append("Quickstart does not give the Temporal UI port of docker-compose.yml")
    for port in re.findall(r'"127\.0\.0\.1:\$\{\w+:-(\d+)\}:\d+"', compose_text):
        if port not in pre:
            errors.append(f"Prerequisites does not name published port {port}")
    wait = set(re.findall(r"--wait-timeout (\d+)", script_text))
    up = re.search(r"up -d --build --wait --wait-timeout (\d+)", script_text).group(1)
    if f"--wait-timeout {up}" not in pre or not wait:
        errors.append("Prerequisites does not cite the --wait-timeout of scripts/demo_check.sh")
    if "no model, no API key and no GPU" not in pre or "ADR-042" not in pre:
        errors.append("Prerequisites must say: no model, no API key and no GPU (ADR-042)")
    return errors


def test_quickstart_matches_the_check_script_and_compose(readme):
    assert check_quickstart(readme, SCRIPT.read_text(), COMPOSE.read_text()) == []


def test_quickstart_is_the_exact_demo_command(readme):
    block = code_blocks("\n".join(sections(readme)["Quickstart"]), "bash")[0]
    assert "docker compose up -d --build --wait --wait-timeout 900" in block
    assert "freight-exception-copilot-v2.git && cd freight-exception-copilot-v2\n" in block


def test_quickstart_checks_catch_changes(readme):
    script, compose = SCRIPT.read_text(), COMPOSE.read_text()
    flag = readme.replace("--build --wait", "--wait", 1)
    assert check_quickstart(flag, script, compose)
    folder = readme.replace(
        "&& cd freight-exception-copilot-v2", "&& cd freight-exception-copilot", 1
    )
    assert check_quickstart(folder, script, compose)
    port = readme.replace("http://127.0.0.1:8080", "http://127.0.0.1:8081", 1)
    assert check_quickstart(port, script, compose)
    wait = readme.replace("`--wait-timeout 900` seconds", "`--wait-timeout 90` seconds", 1)
    assert wait != readme and check_quickstart(wait, script, compose)
    temporal = readme.replace("http://127.0.0.1:8233", "http://127.0.0.1:8234", 1)
    assert temporal != readme and check_quickstart(temporal, script, compose)
    prereq = readme.replace("8233 (Temporal UI), ", "", 1)
    assert prereq != readme and check_quickstart(prereq, script, compose)
    nogpu = readme.replace("no GPU", "a GPU", 1)
    assert check_quickstart(nogpu, script, compose)


def test_the_readme_is_the_script_dev_warning_and_links(readme):
    assert "Never run `docker compose down -v` in the dev folder" in readme
    for line in readme.splitlines():
        if "down -v" in line:
            assert "Never" in line, line
    assert "(docs/results.md#limitations)" in readme
    assert "![Demo](docs/demo.gif)" in readme
    assert "docs/demo_script.md" in readme
    assert "If the image above is missing" in readme
    assert DEMO_DOC.is_file()
    assert "make gate3" in readme and "uv run pytest -v" in readme


# --- diagram ------------------------------------------------------------------------------------

NODE = re.compile(r"^\s*(\w+)\[(.*)\]\s*$", re.M)
EDGE = re.compile(r"^\s*(\w+)\s+(<-->|-->|-\.->)(?:\|[^|]*\|)?\s*(\w+)\s*$", re.M)
MODULE = re.compile(r"\b(\w+)\.py\b")


def imports(src_dir, a, b):
    """True if src/a.py imports module b (at module level or inside a function)."""
    text = (src_dir / f"{a}.py").read_text()
    pattern = (
        rf"^\s*(from\s+(\.|freight_exceptions\.){b}\s+import\b"
        rf"|from\s+(\.|freight_exceptions)\s+import\s+[^\n]*\b{b}\b"
        rf"|import\s+freight_exceptions\.{b}\b)"
    )
    return re.search(pattern, text, re.M) is not None


def diagram_of(readme):
    blocks = code_blocks(readme, "mermaid")
    assert len(blocks) == 1
    return blocks[0]


def check_diagram(block, src_dir):
    errors = []
    modules = {}
    for node_id, label in NODE.findall(block):
        found = MODULE.findall(label)
        if len(found) == 1:
            modules[node_id] = found[0]
        for m in found:
            if not (src_dir / f"{m}.py").is_file():
                errors.append(f"{m}.py is not in src/")
    edges = EDGE.findall(block)
    if not edges or not modules:
        errors.append("diagram has no nodes or edges")
    for a, arrow, b in edges:
        for end in (a, b):
            if end not in {n for n, _ in NODE.findall(block)}:
                errors.append(f"edge uses unknown node {end}")
        if arrow == "-.->" or a not in modules or b not in modules:
            continue
        if not all((src_dir / f"{modules[x]}.py").is_file() for x in (a, b)):
            continue
        if not (
            imports(src_dir, modules[a], modules[b]) or imports(src_dir, modules[b], modules[a])
        ):
            errors.append(f"{modules[a]}.py and {modules[b]}.py import neither the other")
    return errors


def test_diagram_modules_exist_and_solid_arrows_are_imports(readme):
    assert check_diagram(diagram_of(readme), SRC) == []


def test_diagram_names_the_required_modules(readme):
    named = set(MODULE.findall(diagram_of(readme)))
    for m in ("review_route", "timeline", "agent", "reconcile", "workflow", "case_workflow"):
        assert m in named, m
    assert "LangGraph" in diagram_of(readme) and "Temporal" in diagram_of(readme)


def test_reconcile_is_drawn_only_where_the_code_calls_it(readme):
    block = diagram_of(readme)
    ids = {m: i for i, m in NODE_MODULES(block).items()}
    rec = ids["reconcile"]
    drawn = {
        m
        for i, m in NODE_MODULES(block).items()
        for a, _, b in EDGE.findall(block)
        if (a, b) == (rec, i)
    }
    real = {
        p.stem
        for p in SRC.glob("*.py")
        if p.stem != "reconcile" and imports(SRC, p.stem, "reconcile")
    }
    assert drawn == real == {"workflow", "review_route"}


def NODE_MODULES(block):
    out = {}
    for node_id, label in NODE.findall(block):
        found = MODULE.findall(label)
        if len(found) == 1:
            out[node_id] = found[0]
    return out


def test_diagram_checks_catch_changes(readme):
    block = diagram_of(readme)
    assert check_diagram(block.replace("tracing.py", "tracing_x.py", 1), SRC)
    assert check_diagram(block.replace("  rec --> wf\n", "  rec --> tr\n", 1), SRC)
    assert check_diagram(block + "  rr --> ret\n", SRC)
    assert check_diagram(block.replace("  tt --> wf\n", "  tt --> ms\n", 1), SRC)


def test_the_demo_limit_is_stated_under_the_diagram(readme):
    after = readme.split("```\n\nSolid arrows", 1)[1]
    assert "does not run the agent or the workflow steps before" in after
    assert "POST /cases" in after and "ADR-042" in after


# --- docs/demo_script.md --------------------------------------------------------------------------


def golden_actions():
    demo = DEMO_CASES[0]
    assert demo.golden
    data = ROOT / "data"
    scenario = load_scenario(data / demo.folder)
    as_of = date.fromisoformat(scenario["shipment"]["as_of"])
    case = Case(demo.case_ref, scenario["shipment"]["container_no"], "CUSTOMS_HOLD")
    investigate(
        case, scenario, RateTable.load(data / "rates.json"), data / "tariff_tree_subset.json", as_of
    )
    propose(case, scenario)
    return demo.case_ref, case.proposal.actions


def test_demo_script_case_and_action_count_come_from_the_seeded_data():
    ref, actions = golden_actions()
    text = DEMO_DOC.read_text()
    assert f"`{ref}`" in text
    risks = Counter(a.risk for a in actions)
    m = re.search(r"has (\d+) actions, (\d+)\s+`write` and (\d+) `regulated_write`", text)
    assert m, "the script must state the action count and the risk split"
    assert tuple(map(int, m.groups())) == (len(actions), risks["write"], risks["regulated_write"])
    assert sum(risks.values()) == len(actions)


def test_demo_script_queue_size_and_licence_step_match_the_data():
    _, actions = golden_actions()
    text = DEMO_DOC.read_text()
    assert len(DEMO_CASES) == 5 and "Five `DEMO-` cases" in text
    assert any(a.required_role == "licensed_broker" for a in actions)
    assert "Licence ID (customs)" in text
    assert "docs/demo.gif" in text and "never `-v`" in text
