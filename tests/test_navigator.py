"""LLMNavigator through the model interface (R2, ADR-026). Fake backend only: no Ollama."""

import hashlib
import json

import pytest

from freight_exceptions.modelio import BackendUnavailable, FakeBackend
from freight_exceptions.tariff_tree import (
    DEFAULT_MIN_SCORE,
    NAV_PROMPT,
    PROMPTS,
    KeywordNavigator,
    LLMNavigator,
    NavAnswer,
    Node,
    ProductFacts,
    load_nav_prompt,
    render_nav_prompt,
    search,
)


def tree() -> Node:
    return Node(
        "HTS",
        "Harmonized Tariff Schedule",
        children=[
            Node(
                "8471",
                "Automatic data processing machines",
                children=[
                    Node("8471.50.0150", "Processing units, other"),
                    Node("8471.50.0160", "Processing units, parts"),
                ],
            ),
            Node(
                "8517",
                "Telephone sets",
                children=[Node("8517.13.0000", "Smartphones")],
            ),
        ],
    )


FACTS = ProductFacts("A rack-mount server", {"secret_attr": 123})


def reply(*choices: tuple[str, float]) -> str:
    return json.dumps(
        {"choices": [{"code": c, "score": s, "reason": f"because {c}"} for c, s in choices]}
    )


def scripted(root_reply: str, leaf_reply: str = "", **kw) -> FakeBackend:
    def fn(request) -> str:
        return root_reply if "Current node: HTS" in request.prompt_text else leaf_reply

    return FakeBackend(nav_fn=fn, **kw)


def run(backend: FakeBackend, **kw):
    return search(tree(), FACTS, navigator=LLMNavigator(backend, **kw))


# ---------------------------------------------------------------- the prompt file


def test_prompt_is_loaded_from_the_versioned_file_and_hashed():
    template, sha = load_nav_prompt()
    data = (PROMPTS / "tree_nav" / "v1.md").read_bytes()
    assert NAV_PROMPT == "tree_nav/v1"
    assert template == data.decode("utf-8")
    assert sha == hashlib.sha256(data).hexdigest()
    assert LLMNavigator(FakeBackend()).prompt_sha256 == sha


def test_every_call_records_the_prompt_version_and_sha():
    backend = scripted(reply(("8471", 0.9)), reply(("8471.50.0150", 0.8)))
    res = run(backend)
    sha = load_nav_prompt()[1]
    assert {r.prompt_version for r in backend.nav_requests} == {"tree_nav/v1"}
    assert [s.call["prompt_version"] for s in res.steps] == ["tree_nav/v1"] * 2
    assert [s.call["prompt_sha256"] for s in res.steps] == [sha] * 2


def test_the_request_carries_the_answer_schema():
    backend = scripted(reply(("8471", 0.9)), reply(("8471.50.0150", 0.8)))
    run(backend)
    assert backend.nav_requests[0].json_schema == NavAnswer.model_json_schema()


def test_the_prompt_holds_the_product_description_only():
    template, _ = load_nav_prompt()
    root = tree()
    prompt = render_nav_prompt(template, root, root.children, FACTS, 2)
    assert "A rack-mount server" in prompt
    assert "secret_attr" not in prompt and "123" not in prompt
    assert "Attributes" not in template


def test_placeholders_in_product_text_are_not_expanded():
    template, _ = load_nav_prompt()
    root = tree()
    facts = ProductFacts("odd {k} and {children} text")
    prompt = render_nav_prompt(template, root, root.children, facts, 2)
    assert "odd {k} and {children} text" in prompt


# ---------------------------------------------------------------- the answer is checked


def test_a_code_that_was_not_offered_is_an_error_and_is_not_guessed():
    backend = scripted(reply(("9999", 0.9), ("8471", 0.8)))
    res = run(backend)
    assert res.candidates == []
    (step,) = res.steps
    assert step.error == "code not offered: '9999'"
    assert step.choices == [] and step.call is not None
    assert len(backend.nav_requests) == 1  # nothing below the failed step is explored


def test_a_code_offered_elsewhere_in_the_tree_is_not_offered_here():
    res = run(scripted(reply(("8471", 0.9)), reply(("8517.13.0000", 0.9))))
    assert res.candidates == []
    assert res.steps[1].error == "code not offered: '8517.13.0000'"


@pytest.mark.parametrize(
    "text",
    [
        "not json at all",
        "",
        "{}",
        '{"choices": [{"code": "8471", "reason": "x"}]}',  # no score
        '{"choices": [{"code": "8471", "score": 1.5, "reason": "x"}]}',
        '{"choices": [{"code": "8471", "score": -0.1, "reason": "x"}]}',
        '{"choices": [{"code": "8471", "score": "0.9", "reason": "x"}]}',
        '{"choices": [{"code": 8471, "score": 0.9, "reason": "x"}]}',
        '{"choices": [{"code": "8471", "score": 0.9, "reason": "x", "extra": 1}]}',
        '{"choices": [], "extra": 1}',
    ],
)
def test_schema_failure_is_a_recorded_error(text):
    res = run(scripted(text))
    (step,) = res.steps
    assert step.error.startswith("answer failed the schema")
    assert step.choices == [] and res.candidates == []


def test_a_code_named_twice_is_an_error():
    res = run(scripted(reply(("8471", 0.9), ("8471", 0.8))))
    assert res.steps[0].error == "code named twice: '8471'"


def test_more_children_than_the_beam_is_an_error():
    backend = scripted(reply(("8471", 0.9), ("8517", 0.8)))
    res = search(tree(), FACTS, navigator=LLMNavigator(backend), beam=1)
    assert res.steps[0].error == "2 children named, at most 1 allowed"


def test_a_backend_error_is_recorded_on_the_step():
    res = run(FakeBackend(nav_error="timed out after 30s"))
    (step,) = res.steps
    assert step.error == "backend error: timed out after 30s"
    assert res.candidates == []


def test_an_outage_aborts_instead_of_becoming_a_step_error():
    def down(request):
        raise BackendUnavailable("connection failed")

    with pytest.raises(BackendUnavailable):
        run(FakeBackend(nav_fn=down))


def test_an_empty_answer_is_valid_and_finds_nothing():
    res = run(scripted(reply()))
    assert res.candidates == [] and res.steps[0].error is None


# ---------------------------------------------------------------- the minimum score


def test_the_default_minimum_is_fixed_at_one_half():
    assert DEFAULT_MIN_SCORE == 0.5
    assert LLMNavigator(FakeBackend()).min_score == 0.5


def test_weak_children_are_dropped_and_recorded():
    backend = scripted(reply(("8471", 0.9), ("8517", 0.3)), reply(("8471.50.0150", 0.8)))
    res = run(backend)
    assert [c.code for c in res.candidates] == ["8471.50.0150"]
    assert res.steps[0].dropped == [("8517", 0.3)]
    assert [c.node.code for c in res.steps[0].choices] == ["8471"]
    assert res.candidates[0].score == pytest.approx(0.9 + 0.8)


def test_the_minimum_is_inclusive():
    res = run(scripted(reply(("8471", 0.5)), reply(("8471.50.0150", 0.5))))
    assert [c.code for c in res.candidates] == ["8471.50.0150"]
    assert res.steps[0].dropped == []


def test_when_nothing_passes_the_search_returns_no_candidate():
    backend = scripted(reply(("8471", 0.49), ("8517", 0.1)))
    res = run(backend)
    assert res.candidates == []
    assert res.steps[0].dropped == [("8471", 0.49), ("8517", 0.1)]
    assert len(backend.nav_requests) == 1


def test_a_weak_leaf_is_not_returned_as_a_candidate():
    res = run(scripted(reply(("8471", 0.9)), reply(("8471.50.0150", 0.2))))
    assert res.candidates == []
    assert res.steps[1].dropped == [("8471.50.0150", 0.2)]


def test_the_minimum_can_be_set_per_navigator():
    res = run(scripted(reply(("8471", 0.3)), reply(("8471.50.0150", 0.3))), min_score=0.2)
    assert [c.code for c in res.candidates] == ["8471.50.0150"]


# ---------------------------------------------------------------- provenance


def test_every_step_records_backend_model_digest_prompt_tokens_and_seconds():
    backend = scripted(reply(("8471", 0.9)), reply(("8471.50.0150", 0.8)))
    res = run(backend)
    assert res.llm_or_rule_calls == len(res.steps) == 2
    for step in res.steps:
        assert step.call == {
            "backend": "fake",
            "model": "fake-model",
            "model_digest": "fake-digest",
            "prompt_version": "tree_nav/v1",
            "prompt_sha256": load_nav_prompt()[1],
            "tokens_in": step.call["tokens_in"],
            "tokens_out": step.call["tokens_out"],
            "seconds": "0.000",
        }
        assert step.call["tokens_in"] > 0 and step.call["tokens_out"] > 0
    assert [s.parent for s in res.steps] == ["HTS", "8471"]
    assert res.steps[0].offered == ["8471", "8517"]


def test_a_failed_step_still_records_its_call():
    res = run(scripted("garbage"))
    assert res.steps[0].call["prompt_sha256"] == load_nav_prompt()[1]


# ---------------------------------------------------------------- constraints and keyword


def test_constraints_prune_before_the_model_is_asked():
    root = tree()
    root.children[1].constraints = {"portable": {"equals": True}}
    backend = scripted(reply(("8471", 0.9)), reply(("8471.50.0150", 0.8)))
    res = search(root, ProductFacts("server", {"portable": False}), navigator=LLMNavigator(backend))
    assert "8517" not in backend.nav_requests[0].prompt_text.split("Children")[1]
    assert dict(res.rejected)["8517"].startswith("portable=False")


def test_keyword_navigator_is_unchanged_and_has_no_minimum():
    nav = KeywordNavigator()
    assert nav.min_score is None
    root = tree()
    step = nav.choose(root, root.children, ProductFacts("telephone sets"), 2)
    assert step.call is None and step.error is None
    assert [c.node.code for c in step.choices] == ["8517", "8471"]
    res = search(root, ProductFacts("zzz unrelated"), navigator=nav)
    assert res.candidates  # a zero-score keyword branch is still followed, as in M10.1
    assert all(s.dropped == [] for s in res.steps)
