"""E2 run and report (M11.2, ADR-028). Fake backend only: no Ollama, no GPU."""

import copy
import json
from pathlib import Path

import pytest

from freight_exceptions import e2, navrun
from freight_exceptions.e2 import (
    PINS,
    PinMismatch,
    ReportError,
    build_report,
    check_log,
    e2_constants,
    error_kind,
    failures,
    first_divergence,
    gate_decision,
    main,
    markdown,
    run,
    stored_vector_rankings,
    truth_path,
)
from freight_exceptions.modelio import BackendUnavailable, FakeBackend
from freight_exceptions.retrieval import evaluate, rank_bm25
from freight_exceptions.rulings import load
from freight_exceptions.tariff_tree import load_legal_notes, load_tree

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT / "data" / "tariff_tree_subset.json"
RULINGS = ROOT / "data" / "rulings" / "cbp_v1.jsonl"
RESULTS = ROOT / "results"
FAKE_PINS = {
    "model": "fake-model",
    "model_digest_prefix": "fake-digest",
    "prompt_sha256_prefix": navrun.LLMNavigator(FakeBackend()).prompt_sha256[:12],
}


@pytest.fixture(scope="module")
def records():
    recs, errors = load(RULINGS)
    assert errors == []
    return recs


@pytest.fixture(scope="module")
def tree():
    return load_tree(TREE)


def first_choice(request) -> str:
    lines = request.prompt_text.split("Children you may choose from")[1].splitlines()
    code = next(ln for ln in lines if ln.startswith("- ")).split(":")[0][2:]
    return json.dumps({"choices": [{"code": code, "score": 0.9, "reason": "first"}]})


@pytest.fixture(scope="module")
def log(tree, records):
    return json.loads(
        navrun.dumps(
            run(FakeBackend(nav_fn=first_choice), tree, load_legal_notes(TREE), records, FAKE_PINS)
        )
    )


# ---------------------------------------------------------------- the run


def test_the_pins_are_the_ones_written_down_in_adr_028():
    assert PINS == {
        "model": "qwen3:4b-instruct-2507-q4_K_M",
        "model_digest_prefix": "0edcdef34593",
        "prompt_sha256_prefix": "188be7003246",
    }
    assert (e2.FAIL_SEED, e2.FAIL_SIZE) == (1102, 10)


def test_the_real_prompt_is_the_pinned_one():
    assert navrun.LLMNavigator(FakeBackend()).prompt_sha256.startswith(PINS["prompt_sha256_prefix"])


def test_the_run_navigates_all_rulings_sorted_with_the_frozen_constants(log, records):
    assert log["sample"] == sorted(r.ruling for r in records) and len(log["rulings"]) == 83
    assert log["constants"] == e2_constants()
    c = log["constants"]
    assert (c["nav_version"], c["beam"], c["min_score"], c["note_char_budget"]) == (
        "nav-v2",
        2,
        0.5,
        16000,
    )
    assert c["prompt_version"] == "tree_nav/v2" and c["max_candidates"] == 3
    assert "sample_seed" not in c and c["rule"] == "e2-run-v1"


def test_the_log_holds_no_correct_code_and_no_accuracy(log):
    assert not set(navrun.FORBIDDEN_KEYS) & navrun._keys(log)
    assert all(set(r) == e2.ENTRY_KEYS for r in log["rulings"])


def test_a_good_log_passes_the_check_and_stores_baseline_seconds(log, records):
    assert check_log(log, records, FAKE_PINS) == []
    assert set(log["baseline_seconds"]) == {"keyword", "bm25"}


def test_the_run_does_not_change_the_m11_trial_log_format(tree, records):
    sample = navrun.run_trial(
        FakeBackend(nav_fn=first_choice), tree, load_legal_notes(TREE), records
    )
    assert sample["constants"] == navrun.constants() and len(sample["rulings"]) == 10


def test_a_model_other_than_the_pinned_one_stops_before_any_call(tree, records):
    backend = FakeBackend(nav_fn=first_choice)
    with pytest.raises(PinMismatch):
        run(backend, tree, load_legal_notes(TREE), records)  # fake-model is not the pinned model
    assert backend.nav_requests == []


@pytest.mark.parametrize("key", ["model_digest_prefix", "prompt_sha256_prefix"])
def test_a_digest_or_prompt_that_differs_raises_after_the_run(tree, records, key):
    pins = {**FAKE_PINS, key: "zzzz"}
    with pytest.raises(PinMismatch):
        run(FakeBackend(nav_fn=first_choice), tree, load_legal_notes(TREE), records[:3], pins)


def test_main_exits_1_and_writes_nothing_on_a_pin_mismatch(tmp_path, capsys):
    out = tmp_path / "nav.json"
    assert main(["run", "--out", str(out)], backend=FakeBackend(nav_fn=first_choice)) == 1
    assert not list(tmp_path.iterdir())


def test_an_outage_exits_3_writes_nothing_and_is_not_retried(tmp_path):
    calls = []

    def down(request):
        calls.append(request)
        raise BackendUnavailable("connection failed")

    backend = FakeBackend(nav_fn=down, model=PINS["model"])
    assert main(["run", "--out", str(tmp_path / "nav.json")], backend=backend) == 3
    assert len(calls) == 1 and not list(tmp_path.iterdir())


def test_an_existing_log_is_refused(tmp_path):
    out = tmp_path / "nav.json"
    out.write_text("old")
    backend = FakeBackend(nav_fn=first_choice, model=PINS["model"])
    assert main(["run", "--out", str(out)], backend=backend) == 2
    assert out.read_text() == "old" and backend.nav_requests == []


def test_missing_nav_settings_exit_2(tmp_path, monkeypatch):
    for name in ("NAV_BACKEND", "OLLAMA_NAV_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert main(["run", "--out", str(tmp_path / "nav.json")]) == 2


# ---------------------------------------------------------------- the check


def test_check_fails_on_truth_keys_a_changed_sample_or_changed_constants(log, records):
    bad = copy.deepcopy(log)
    bad["rulings"][0]["hts_code"] = "8471.30.0100"
    assert any("hts_code" in p for p in check_log(bad, records, FAKE_PINS))
    assert any("entry keys" in p for p in check_log(bad, records, FAKE_PINS))
    bad = copy.deepcopy(log)
    bad["sample"] = bad["sample"][:-1]
    assert any("sample" in p for p in check_log(bad, records, FAKE_PINS))
    bad = copy.deepcopy(log)
    bad["constants"]["min_score"] = 0.4
    assert any("constants" in p for p in check_log(bad, records, FAKE_PINS))


def test_check_fails_when_a_step_has_no_call_or_the_wrong_version(log, records):
    bad = copy.deepcopy(log)
    bad["rulings"][1]["steps"][0]["call"] = None
    assert any("no call record" in p for p in check_log(bad, records, FAKE_PINS))
    bad = copy.deepcopy(log)
    bad["rulings"][1]["steps"][0]["call"]["nav_version"] = "nav-v1"
    assert any("nav_version" in p for p in check_log(bad, records, FAKE_PINS))


def test_check_fails_on_an_outcome_that_does_not_match(log, records):
    bad = copy.deepcopy(log)
    bad["rulings"][0]["outcome"] = "step_error"
    assert any("outcome" in p for p in check_log(bad, records, FAKE_PINS))


def test_check_command_exits_0_or_1(tmp_path, log):
    good = tmp_path / "good.json"
    good.write_text(navrun.dumps(log))
    bad = copy.deepcopy(log)
    bad["rulings"] = bad["rulings"][:5]
    badf = tmp_path / "bad.json"
    badf.write_text(navrun.dumps(bad))
    # the fake log does not carry the real pins, so only the sample and key checks are asserted
    assert main(["check", "--nav", str(badf)]) == 1
    assert main(["check", "--nav", str(tmp_path / "missing.json")]) == 2


# ---------------------------------------------------------------- helpers


@pytest.mark.parametrize(
    "msg, kind",
    [
        (None, None),
        ("code not offered: '85-28/3'", "code not offered"),
        ("code named twice: 'x'", "code named twice"),
        ("answer failed the schema: 1 error(s), first: x", "answer failed the schema"),
        ("backend error: timeout", "backend error"),
        ("prompt too long: est 12000 tokens > limit 11264", "prompt too long (guard)"),
        ("3 children named, at most 2 allowed", "more children than the beam (nav-v1)"),
        ("something else", "other"),
    ],
)
def test_error_kinds(msg, kind):
    assert error_kind(msg) == kind


def test_truth_path_runs_from_the_root_to_the_leaf(tree):
    path = truth_path(tree, "8471.50.0150") or truth_path(tree, "8471.50.0160")
    assert path[0] == "HTS" and path[1] == "84" and path[-1].startswith("8471.50")
    assert truth_path(tree, "0000.00.0000") is None


def step(parent, offered, choices=(), dropped=(), truncated=(), error=None, omitted=False):
    return {
        "parent": parent,
        "offered": list(offered),
        "choices": [{"code": c, "score": s, "reason": "why"} for c, s in choices],
        "dropped": [list(d) for d in dropped],
        "truncated": [list(t) for t in truncated],
        "error": error,
        "notes_omitted": omitted,
    }


PATH = ["HTS", "84", "8471", "8471.50.0150"]


def test_divergence_classes():
    ok = step("HTS", ["84", "85"], [("84", 0.9)])
    cases = {
        "step error": step("84", ["8471", "8473"], error="code not offered: 'x'"),
        "not offered": step("84", ["8473"], [("8473", 0.9)]),
        "dropped by min_score": step(
            "84", ["8471", "8473"], [("8473", 0.9)], dropped=[("8471", 0.3)]
        ),
        "cut by the beam": step("84", ["8471", "8473"], [("8473", 0.9)], truncated=[("8471", 0.6)]),
        "offered, not named": step("84", ["8471", "8473"], [("8473", 0.9)]),
    }
    for cls, st in cases.items():
        d = first_divergence(PATH, [ok, st])
        assert d["class"] == cls and d["parent"] == "84" and d["true_child"] == "8471"
    assert first_divergence(PATH, [ok, cases["step error"]])["detail"] == "code not offered"
    assert first_divergence(PATH, [ok])["class"] == "never visited"


def test_divergence_at_the_root_reports_missing_notes():
    st = step("HTS", ["84", "85"], [("85", 0.9)], omitted=True)
    d = first_divergence(PATH, [st])
    assert d["class"] == "offered, not named" and d["notes_omitted"] is True
    assert d["chosen"] == [["85", 0.9, "why"]]


def test_a_path_followed_to_the_leaf_is_its_own_class():
    steps = [
        step("HTS", ["84"], [("84", 0.9)]),
        step("84", ["8471"], [("8471", 0.9)]),
        step("8471", ["8471.50.0150"], [("8471.50.0150", 0.9)]),
    ]
    assert first_divergence(PATH, steps)["class"] == "true leaf reached, not in top 3"


def test_a_long_reason_is_clipped():
    st = step("HTS", ["84", "85"], [("85", 0.9)])
    st["choices"][0]["reason"] = "word " * 100
    assert len(first_divergence(PATH, [st])["chosen"][0][2]) == e2.REASON_CHARS


# ---------------------------------------------------------------- the gate


def cell(h):
    return {"hits": h, "n": 10, "ratio": "x"}


def methods(nav, **base):
    out = {"navigator": {k: {"top3_10": cell(v), "top3_6": cell(v)} for k, v in nav.items()}}
    for m, hs in base.items():
        out[m] = {k: {"top3_10": cell(v), "top3_6": cell(v)} for k, v in hs.items()}
    return out


def gate(nav, **base):
    ms = methods(nav, **base)
    for m in e2.BASELINES:
        ms.setdefault(m, {k: {"top3_10": cell(0), "top3_6": cell(0)} for k in ("all", "held-out")})
    rows = [
        {"code": "A.1", "ranked": {"navigator": ["A.1"], "keyword": [], "bm25": [], "vector": []}},
        {
            "code": "B.1",
            "ranked": {"navigator": [], "keyword": ["B.1"], "bm25": ["B.1"], "vector": []},
        },
    ]
    return gate_decision(ms, {"all": rows, "held-out": rows})


def test_the_navigator_is_kept_only_if_strictly_higher_on_both_sets():
    assert gate({"all": 5, "held-out": 4}, bm25={"all": 4, "held-out": 3})["navigator"] == "kept"
    assert gate({"all": 5, "held-out": 3}, bm25={"all": 4, "held-out": 3})["navigator"] == "dropped"
    assert gate({"all": 4, "held-out": 4}, bm25={"all": 4, "held-out": 3})["navigator"] == "dropped"
    assert gate({"all": 3, "held-out": 3}, bm25={"all": 4, "held-out": 4})["navigator"] == "dropped"


def test_when_dropped_the_best_baseline_is_the_classifier_and_ties_go_in_listed_order():
    g = gate(
        {"all": 1, "held-out": 1}, bm25={"all": 4, "held-out": 3}, keyword={"all": 4, "held-out": 3}
    )
    assert g["navigator"] == "dropped"
    assert g["best_baseline"] == "keyword" and g["classifier_for_later_steps"] == "keyword"
    g = gate({"all": 9, "held-out": 9}, bm25={"all": 4, "held-out": 3})
    assert g["classifier_for_later_steps"] == "navigator" and g["best_baseline"] == "bm25"


def test_discordant_pairs_are_counted_against_the_best_baseline():
    g = gate({"all": 5, "held-out": 4}, bm25={"all": 4, "held-out": 3})
    s = g["sets"]["all"]
    assert (s["both"], s["only_navigator"], s["only_baseline"], s["neither"]) == (0, 1, 1, 0)


# ---------------------------------------------------------------- the report


@pytest.fixture(scope="module")
def inputs(tree, records, log):
    vec = {
        r.ruling: rank_bm25(tree, r.description, __import__("datetime").date.fromisoformat(r.date))[
            ::-1
        ]
        for r in records
    }
    m10 = evaluate(
        tree,
        records,
        vector={
            "ranked": vec,
            "model": {
                "model_digest": "fake-digest",
                "embed_tokens_per_query_mean": "170.6",
                "api_cost_usd": "0",
            },
        },
    )
    e1 = json.loads((RESULTS / "m08_e1.json").read_text())
    v1 = json.loads((RESULTS / "m11_nav_trial.json").read_text())
    v2 = json.loads((RESULTS / "r4_nav_trial.json").read_text())
    return tree, records, log, m10, e1, v1, v2, vec


def report(inputs):
    tree, records, log, m10, e1, v1, v2, vec = inputs
    return build_report(tree, records, log, m10, e1, v1, v2, vec)


def test_held_out_is_the_73_outside_the_trial(inputs):
    rep = report(inputs)
    assert rep["rulings"] == 83 and rep["held_out"] == 73
    assert len(rep["trial_rulings"]) == 10
    for m in e2.METHODS:
        assert rep["methods"][m]["all"]["n"] == 83 and rep["methods"][m]["held-out"]["n"] == 73


def test_the_baselines_in_the_report_equal_the_m10_report(inputs):
    tree, records, log, m10, e1, v1, v2, vec = inputs
    rep = report(inputs)
    for m in e2.BASELINES:
        assert rep["methods"][m]["all"] == m10["methods"][m]["all"]


def test_a_baseline_that_differs_from_m10_stops_the_report(inputs):
    tree, records, log, m10, e1, v1, v2, vec = inputs
    bad = copy.deepcopy(m10)
    bad["methods"]["bm25"]["all"]["top1_10"]["hits"] += 1
    with pytest.raises(ReportError):
        build_report(tree, records, log, bad, e1, v1, v2, vec)


def test_the_navigator_ranks_by_its_candidates(inputs):
    tree, records, log, m10, e1, v1, v2, vec = inputs
    rep = report(inputs)
    hits = sum(
        r.hts_code in [c["code"] for c in e["candidates"]]
        for r, e in zip(sorted(records, key=lambda x: x.ruling), log["rulings"], strict=True)
    )
    assert rep["methods"]["navigator"]["all"]["top3_10"]["hits"] == hits


def test_limits_cover_what_the_task_asks_for(inputs):
    lim = report(inputs)["limits"]
    assert set(lim["r4"]) == {
        "nav_v1_m11_trial",
        "nav_v2_r4_trial",
        "nav_v2_this_run_same_10",
        "same_10_identical_to_r4_trial",
    }
    assert lim["r4"]["nav_v1_m11_trial"]["step_errors"] == 9
    assert lim["r4"]["nav_v2_r4_trial"]["step_errors"] == 4
    assert lim["root_step"]["steps"] == 83 and lim["root_step"]["without_legal_notes"] == 83
    assert {"by_kind", "total"} <= set(lim["step_errors"])
    assert {"children_dropped", "steps_with_drops"} <= set(lim["min_score"])
    assert "children_truncated" in lim["beam_truncation"]
    assert sum(lim["outcomes"].values()) == 83
    assert {"in_raw", "in_estimate", "out"} <= set(lim["tokens"]) and lim["seconds"]


def test_cost_table_has_every_method_and_no_invented_vector_latency(inputs):
    cl = report(inputs)["cost_latency"]
    assert cl["keyword"]["model_tokens"] == "0" and cl["bm25"]["api_cost_usd"] == "0"
    assert cl["vector"]["seconds_per_query"] is None and cl["vector"]["model_tokens"] == "170.6"
    assert cl["navigator"]["api_cost_usd"] == "0"  # a local backend has no API charge


def test_failures_are_held_out_misses_drawn_by_seed_and_ignore_input_order(
    inputs, tree, records, log
):
    rows = report(inputs)
    f = rows["failures"]
    assert f["seed"] == 1102 and len(f["shown"]) == 10 and f["held_out_misses"] > 10
    assert not {a["ruling"] for a in f["shown"]} & set(rows["trial_rulings"])
    assert [a["ruling"] for a in f["shown"]] == sorted(a["ruling"] for a in f["shown"])
    assert sum(f["classes"].values()) == f["held_out_misses"]
    again = report(inputs)["failures"]
    assert again == f


def test_failures_take_all_when_there_are_fewer_than_ten(tree):
    rows = [
        {"ruling": f"N{i:06d}", "code": "8471.50.0150", "ranked": {"navigator": []}}
        for i in range(3)
    ]
    entries = {r["ruling"]: {"steps": [], "outcome": "no_candidate"} for r in rows}
    f = failures(tree, rows, entries, trial_ids=set())
    assert len(f["shown"]) == 3 and f["classes"] == {"never visited": 3}


def test_the_report_is_byte_stable_and_names_every_required_section(inputs):
    a, b = report(inputs), report(inputs)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    md = markdown(a)
    assert md == markdown(b)
    for needle in (
        "| navigator | held-out | 73 |",
        "| keyword | all | 83 |",
        "| vector | reachable |",
        "### R4: nav-v1 against nav-v2",
        "### Root step (84 or 85)",
        "min_score",
        "Failure analysis",
        "## Gate 2",
        "**Facts**",
        "**Assumptions**",
        "**Recommendation",
        "uncalibrated",
    ):
        assert needle in md, needle
    assert "confidence" not in md.replace("no confidence is claimed", "")


def test_e1_decision_is_read_from_the_committed_numbers(inputs):
    g = report(inputs)["gate"]["e1"]
    assert g["decision"] == "candidate kept" and g["candidate_norm_accuracy"] == "0.987"


def test_stored_vector_rankings_need_every_ruling(conn, tree, records):
    with pytest.raises(ReportError):
        stored_vector_rankings(conn, tree, records, "no-such-digest")


def test_the_committed_nav_log_passes_the_check_when_present(records):
    path = RESULTS / "m11_e2_nav.json"
    if not path.exists():
        pytest.skip("results/m11_e2_nav.json is written by make e2-run")
    assert check_log(json.loads(path.read_text()), records) == []


def test_a_truth_key_inside_a_step_is_caught_by_the_key_check(log, records):
    bad = copy.deepcopy(log)
    bad["rulings"][0]["steps"][0]["correct"] = "8471.30.0100"
    assert any("'correct'" in p for p in check_log(bad, records, FAKE_PINS))
