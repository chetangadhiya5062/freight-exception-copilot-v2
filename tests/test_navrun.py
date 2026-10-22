"""The M11.1 navigation trial (ADR-027). Fake backend only: no Ollama, no GPU."""

import json
from pathlib import Path

import pytest

from freight_exceptions import navrun
from freight_exceptions.modelio import BackendUnavailable, FakeBackend
from freight_exceptions.navrun import (
    NAV_TRIAL_SEED,
    NAV_TRIAL_SIZE,
    check_run,
    constants,
    dumps,
    main,
    run_trial,
    trial_sample,
)
from freight_exceptions.rulings import load
from freight_exceptions.tariff_tree import load_legal_notes, load_tree

DATA = Path(__file__).resolve().parent.parent / "data"
TREE = DATA / "tariff_tree_subset.json"
RULINGS = DATA / "rulings" / "cbp_v1.jsonl"

# Computed from the seed before any model call and written down here (ADR-027)
PINNED_SAMPLE = [
    "N346879",
    "N347058",
    "N347241",
    "N348752",
    "N349916",
    "N355859",
    "N356789",
    "N357655",
    "N358086",
    "N361030",
]


@pytest.fixture(scope="module")
def records():
    recs, errors = load(RULINGS)
    assert errors == []
    return recs


def first_choice(request) -> str:
    """Names the first offered child with score 0.9, so every search walks to a leaf."""
    lines = request.prompt_text.split("Children you may choose from")[1].splitlines()
    code = next(ln for ln in lines if ln.startswith("- ")).split(":")[0][2:]
    return json.dumps({"choices": [{"code": code, "score": 0.9, "reason": "first"}]})


def trial(backend=None, records_=None):
    recs = records_ if records_ is not None else load(RULINGS)[0]
    return run_trial(
        backend or FakeBackend(nav_fn=first_choice),
        load_tree(TREE),
        load_legal_notes(TREE),
        recs,
    )


# ---------------------------------------------------------------- the sample


def test_the_seed_and_size_are_the_ones_written_down():
    assert (NAV_TRIAL_SEED, NAV_TRIAL_SIZE) == (1101, 10)


def test_the_sample_is_the_pinned_ten(records):
    assert [r.ruling for r in trial_sample(records)] == PINNED_SAMPLE


def test_the_sample_does_not_depend_on_the_order_of_the_input(records):
    assert trial_sample(list(reversed(records))) == trial_sample(records)


def test_a_different_seed_would_pick_other_rulings(records, monkeypatch):
    monkeypatch.setattr(navrun, "NAV_TRIAL_SEED", 1102)
    assert [r.ruling for r in trial_sample(records)] != PINNED_SAMPLE


def test_the_sample_is_not_the_m09_hand_check_sample(records):
    from freight_exceptions.rulings import sample

    assert {r.ruling for r in sample(records)} != set(PINNED_SAMPLE)


# ---------------------------------------------------------------- the log


def test_the_log_has_ten_rulings_with_steps_tokens_and_paths():
    run = trial()
    assert run["sample"] == PINNED_SAMPLE and len(run["rulings"]) == 10
    for r in run["rulings"]:
        assert r["steps"] and r["outcome"] == "candidates"
        assert r["candidates"][0]["path"]
        for s in r["steps"]:
            c = s["call"]
            assert c["tokens_in"] > 0 and c["tokens_out"] > 0 and c["tokens_in_est"] > 0
            assert c["prompt_version"] == "tree_nav/v2" and len(c["prompt_sha256"]) == 64
            assert c["tokens_in_partial"] is False
    assert run["outcomes"] == {"candidates": 10, "no_candidate": 0, "step_error": 0}


def test_the_log_holds_no_correct_code_and_no_accuracy():
    text = dumps(trial())
    keys = navrun._keys(json.loads(text))
    assert not set(navrun.FORBIDDEN_KEYS) & keys
    recs = load(RULINGS)[0]
    for r in trial_sample(recs):
        assert r.hts_code not in text  # a ruling's answer is never written next to its run


def test_the_ruling_description_is_what_the_model_is_asked_about(records):
    backend = FakeBackend(nav_fn=first_choice)
    trial(backend)
    root_prompts = [
        r.prompt_text for r in backend.nav_requests if "Current node: HTS" in r.prompt_text
    ]
    assert len(root_prompts) == 10
    for want, prompt in zip(trial_sample(records), root_prompts, strict=True):
        assert want.description in prompt
        assert want.hts_code not in prompt and want.subject not in prompt


def test_each_search_is_dated_by_its_ruling(records):
    run = trial()
    # no step offers a node that was not in force: the 8504.40.9570 change is the only dated one
    assert all(r["date"] >= "2022-01-01" for r in run["rulings"])
    assert [r["date"] for r in run["rulings"]] == [x.date for x in trial_sample(records)]


def test_the_root_step_sends_no_legal_notes_and_says_so():
    run = trial()
    for r in run["rulings"]:
        root = r["steps"][0]
        assert root["parent"] == "HTS" and root["offered"] == ["84", "85"]
        assert root["notes_omitted"] is True and root["notes_sent"] == []
    assert run["totals"]["notes_omitted_steps"] >= 10


def test_later_steps_send_note_ids_not_text():
    run = trial()
    sent = [i for r in run["rulings"] for s in r["steps"] for i in s["notes_sent"]]
    notes = load_legal_notes(TREE)
    assert sent and all(i in notes for i in sent)
    assert not any(notes[i][:40] in dumps(run) for i in set(sent))


def test_totals_add_up_and_show_partial_counts_and_errors():
    def tokens_cached(request):
        return first_choice(request)

    run = trial(FakeBackend(nav_fn=tokens_cached))
    steps = [s for r in run["rulings"] for s in r["steps"]]
    t = run["totals"]
    assert t["steps"] == len(steps)
    assert t["tokens_in"] == sum(s["call"]["tokens_in"] for s in steps)
    assert t["tokens_in_est"] == sum(s["call"]["tokens_in_est"] for s in steps)
    assert t["tokens_in_partial_steps"] == 0 and t["tokens_in_missing"] == 0
    bad = trial(FakeBackend(nav_fn=lambda r: "not json"))
    assert bad["outcomes"] == {"candidates": 0, "no_candidate": 0, "step_error": 10}
    assert bad["totals"]["step_errors"] == 10


def test_a_weak_answer_is_recorded_as_no_candidate_with_dropped_children():
    weak = FakeBackend(
        nav_fn=lambda r: json.dumps(
            {"choices": [{"code": first_code(r), "score": 0.2, "reason": "weak"}]}
        )
    )
    run = trial(weak)
    assert run["outcomes"] == {"candidates": 0, "no_candidate": 10, "step_error": 0}
    assert run["totals"]["dropped_children"] == 10


def first_code(request) -> str:
    return json.loads(first_choice(request))["choices"][0]["code"]


def test_the_log_is_byte_stable_with_the_fake_backend():
    assert dumps(trial()) == dumps(trial())


def test_constants_in_the_log_are_the_ones_in_the_code():
    assert trial()["constants"] == constants()
    c = constants()
    assert (c["min_score"], c["beam"], c["max_candidates"]) == (0.5, 2, 3)
    assert (c["note_char_budget"], c["output_reserve_tokens"]) == (16000, 1024)
    assert (c["cautious_chars_per_token"], c["optimistic_chars_per_token"]) == (3.0, 6.0)


# ---------------------------------------------------------------- the command


def test_trial_writes_the_log_and_check_passes(tmp_path, capsys):
    out = tmp_path / "run.json"
    backend = FakeBackend(nav_fn=first_choice)
    assert main(["trial", "--out", str(out)], backend=backend) == 0
    assert "wrote" in capsys.readouterr().out
    assert main(["check", "--run", str(out)]) == 0
    assert "gate: MET" in capsys.readouterr().out


def test_trial_refuses_an_existing_out_file(tmp_path, capsys):
    out = tmp_path / "run.json"
    out.write_text("old")
    backend = FakeBackend(nav_fn=first_choice)
    assert main(["trial", "--out", str(out)], backend=backend) == 2
    assert out.read_text() == "old" and backend.nav_requests == []


def test_an_outage_aborts_with_exit_3_and_writes_nothing(tmp_path, capsys):
    calls = []

    def down(request):
        calls.append(request)
        raise BackendUnavailable("connection failed")

    out = tmp_path / "run.json"
    assert main(["trial", "--out", str(out)], backend=FakeBackend(nav_fn=down)) == 3
    assert not out.exists() and len(calls) == 1  # not retried
    assert not list(tmp_path.iterdir())


def test_missing_nav_settings_exit_2(tmp_path, monkeypatch, capsys):
    for name in ("NAV_BACKEND", "OLLAMA_NAV_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert main(["trial", "--out", str(tmp_path / "run.json")]) == 2


# ---------------------------------------------------------------- the check


def good_run() -> dict:
    return json.loads(dumps(trial()))


def test_check_passes_on_a_good_run(records):
    assert check_run(good_run(), records) == []


def test_check_fails_when_the_sample_is_changed(records):
    run = good_run()
    run["sample"][0] = "N000000"
    assert any("seeded sample" in e for e in check_run(run, records))
    run = good_run()
    run["rulings"].pop()
    assert any("differ from the sample" in e for e in check_run(run, records))


def test_check_fails_without_steps_or_tokens(records):
    run = good_run()
    run["rulings"][0]["steps"] = []
    assert any("no steps" in e for e in check_run(run, records))
    run = good_run()
    run["rulings"][1]["steps"][0]["call"]["tokens_in"] = None
    assert any("no tokens_in" in e for e in check_run(run, records))
    run = good_run()
    run["rulings"][1]["steps"][0]["call"] = None
    assert any("no call record" in e for e in check_run(run, records))


def test_check_accepts_a_guard_error_without_tokens(records):
    run = good_run()
    step = run["rulings"][0]["steps"][0]
    step["call"]["tokens_in"] = step["call"]["tokens_out"] = None
    step["error"] = "backend error: prompt too long: est 99999 tokens > limit 11264"
    # the error text from the step starts with "backend error: ", so this is still flagged
    assert any("no tokens_in" in e for e in check_run(run, records))
    step["error"] = "prompt too long: est 99999 tokens > limit 11264"
    run["rulings"][0]["outcome"] = "candidates"
    assert not any("no tokens_in" in e for e in check_run(run, records))


def test_check_fails_on_accuracy_keys_and_changed_constants(records):
    run = good_run()
    run["rulings"][0]["hts_code"] = "8471.50.0150"
    assert any("must not hold 'hts_code'" in e for e in check_run(run, records))
    run = good_run()
    run["constants"]["min_score"] = 0.3
    assert any("constants differ" in e for e in check_run(run, records))


M11_LOG = Path(__file__).resolve().parent.parent / "results" / "m11_nav_trial.json"


def test_the_m11_log_declares_no_version_and_still_passes_the_check(records):
    run = json.loads(M11_LOG.read_text(encoding="utf-8"))
    assert "nav_version" not in run["constants"]
    assert check_run(run, records) == []


def test_the_m11_log_fails_if_one_of_its_nav_v1_constants_is_changed(records):
    run = json.loads(M11_LOG.read_text(encoding="utf-8"))
    run["constants"]["beam"] = 3
    assert any("constants differ" in e and "nav-v1" in e for e in check_run(run, records))


def test_a_new_log_declares_nav_v2_in_constants_and_in_every_call(records):
    run = good_run()
    assert run["constants"]["nav_version"] == "nav-v2"
    assert all(s["call"]["nav_version"] == "nav-v2" for r in run["rulings"] for s in r["steps"])
    run["rulings"][0]["steps"][0]["call"]["nav_version"] = "nav-v1"
    assert any("nav_version is not nav-v2" in e for e in check_run(run, records))


def test_a_nav_v2_log_is_checked_against_the_current_constants(records):
    run = good_run()
    run["constants"]["min_score"] = 0.3
    assert any("constants differ" in e and "nav-v2" in e for e in check_run(run, records))


def test_a_log_cannot_pass_as_nav_v2_with_the_old_constants(records):
    run = good_run()
    del run["constants"]["nav_version"]  # now read as nav-v1, but its calls say nav-v2
    assert any("nav_version is not nav-v1" in e for e in check_run(run, records))


def test_an_unknown_navigator_version_fails(records):
    run = good_run()
    run["constants"]["nav_version"] = "nav-v9"
    assert any("unknown navigator version 'nav-v9'" in e for e in check_run(run, records))


def test_truncated_children_are_in_the_step_records_and_totals(records):
    def three(request) -> str:
        lines = request.prompt_text.split("Children you may choose from")[1].splitlines()
        codes = [ln.split(":")[0][2:] for ln in lines if ln.startswith("- ")][:3]
        return json.dumps({"choices": [{"code": c, "score": 0.9, "reason": "x"} for c in codes]})

    run = json.loads(dumps(trial(FakeBackend(nav_fn=three))))
    steps = [s for r in run["rulings"] for s in r["steps"]]
    n = sum(len(s["truncated"]) for s in steps)
    assert n > 0 and run["totals"]["truncated_children"] == n
    assert all(len(s["choices"]) <= 2 for s in steps)
    assert check_run(run, records) == []


def test_check_fails_when_the_outcome_does_not_match_the_data(records):
    run = good_run()
    run["rulings"][0]["outcome"] = "no_candidate"
    assert any("outcome does not match" in e for e in check_run(run, records))
    run = good_run()
    run["rulings"][0]["candidates"][0]["path"] = []
    assert any("has no path" in e for e in check_run(run, records))


def test_check_with_a_missing_file_exits_2(tmp_path, capsys):
    assert main(["check", "--run", str(tmp_path / "none.json")]) == 2
