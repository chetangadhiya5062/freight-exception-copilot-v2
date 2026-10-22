"""Retrieval baselines (M10.1, ADR-024): leaf documents, BM25, ranking, top-k scoring, report."""

import json
import math
from datetime import date
from pathlib import Path

import pytest

from freight_exceptions import retrieval
from freight_exceptions.retrieval import (
    BM25,
    evaluate,
    leaf_documents,
    main,
    rank_bm25,
    rank_keyword,
    top_k_hit,
)
from freight_exceptions.rulings import Ruling
from freight_exceptions.tariff_tree import Node, load_tree, terms, tokens

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT / "data" / "tariff_tree_subset.json"
RULINGS = ROOT / "data" / "rulings" / "cbp_v1.jsonl"
COMMITTED = ROOT / "results" / "m10_baselines.json"


def leaf(code, desc, **kw):
    return Node(code=code, description=desc, **kw)


def small_tree() -> Node:
    return Node(
        code="HTS",
        description="Harmonized Tariff Schedule curated subset",
        children=[
            Node(
                code="84",
                description="Machinery",
                keywords=["machine"],
                children=[
                    Node(
                        code="8471",
                        description="Automatic data processing machines",
                        children=[
                            leaf("8471.50.0150", "Other", valid_to=date(2026, 6, 30)),
                            leaf("8471.50.0160", "Other", valid_from=date(2026, 7, 1)),
                            leaf("8471.60.1000", "Keyboards"),
                        ],
                    ),
                    Node(
                        code="8517",
                        description="Telephone sets",
                        children=[
                            Node(
                                code="8517/1",
                                description="Smartphones",
                                children=[leaf("8517.13.0000", "Smartphones")],
                            )
                        ],
                    ),
                ],
            )
        ],
    )


def ruling(n, code, description, day="2026-01-15"):
    return Ruling(
        ruling=f"N{n:06d}",
        date=day,
        hts_code=code,
        subject="Subject",
        description=description,
        source_url=f"https://rulings.cbp.gov/ruling/N{n:06d}",
        text_sha256="0" * 64,
    )


# ------------------------------------------------------------------ terms


def test_terms_keeps_repeats_and_tokens_is_their_set():
    text = "Printers and printers of the data units; cables"
    assert terms(text).count("printer") == 2
    assert tokens(text) == set(terms(text))


# ------------------------------------------------------------------ leaf documents


def test_leaf_document_holds_path_descriptions_and_keywords_but_not_root_or_codes():
    docs = {d.code: d for d in leaf_documents(small_tree(), date(2026, 8, 1))}
    words = set(docs["8471.60.1000"].terms)
    assert {"machinery", "machine", "automatic", "data", "processing", "keyboard"} <= words
    assert "harmonized" not in words and "8471" not in words


def test_a_leaf_called_other_still_carries_its_parents_words():
    docs = {d.code: d for d in leaf_documents(small_tree(), date(2026, 1, 15))}
    assert "processing" in docs["8471.50.0150"].terms


def test_leaf_documents_respect_the_valid_dates_of_leaves():
    before = {d.code for d in leaf_documents(small_tree(), date(2026, 6, 30))}
    after = {d.code for d in leaf_documents(small_tree(), date(2026, 7, 1))}
    assert "8471.50.0150" in before and "8471.50.0160" not in before
    assert "8471.50.0160" in after and "8471.50.0150" not in after


def test_a_group_out_of_force_hides_its_subtree():
    tree = small_tree()
    tree.children[0].children[1].valid_to = date(2026, 1, 1)
    codes = {d.code for d in leaf_documents(tree, date(2026, 2, 1))}
    assert "8517.13.0000" not in codes


def test_groups_are_not_leaves():
    codes = {d.code for d in leaf_documents(small_tree(), date(2026, 8, 1))}
    assert "8517/1" not in codes and "8517.13.0000" in codes


# ------------------------------------------------------------------ BM25


def corpus():
    return BM25(
        [
            ("A", ["red", "apple", "apple"]),
            ("B", ["green", "apple"]),
            ("C", ["blue", "pear", "pear", "pear"]),
        ]
    )


def test_bm25_scores_equal_the_hand_computed_values():
    idf = math.log(1 + (3 - 2 + 0.5) / (2 + 0.5))
    a = idf * 2 * 2.2 / (2 + 1.2 * (1 - 0.75 + 0.75 * 3 / 3))
    b = idf * 1 * 2.2 / (1 + 1.2 * (1 - 0.75 + 0.75 * 2 / 3))
    scores = dict(corpus().scores(["apple"]))
    assert scores["A"] == pytest.approx(a) and round(a, 4) == 0.6463
    assert scores["B"] == pytest.approx(b) and round(b, 4) == 0.5442
    assert scores["C"] == 0


def test_bm25_rarer_terms_weigh_more():
    c = corpus()
    assert dict(c.scores(["pear"]))["C"] > dict(c.scores(["apple"]))["B"]


def test_bm25_counts_a_repeated_query_term_once():
    assert corpus().scores(["apple", "apple"]) == corpus().scores(["apple"])


def test_bm25_unknown_term_scores_nothing():
    assert all(s == 0 for _, s in corpus().scores(["zebra"]))


def test_bm25_idf_never_negative_when_a_term_is_in_every_document():
    c = BM25([("A", ["x", "y"]), ("B", ["x"])])
    assert all(s > 0 for _, s in c.scores(["x"]))


def test_rank_bm25_orders_by_score_then_code_and_drops_zero_scores():
    tree = small_tree()
    ranked = rank_bm25(tree, "keyboard for data processing", date(2026, 8, 1))
    assert ranked[0] == "8471.60.1000"
    assert "8517.13.0000" not in ranked
    tied = rank_bm25(tree, "other", date(2026, 8, 1))
    assert tied == sorted(tied)


def test_rank_bm25_ignores_leaves_not_in_force():
    assert "8471.50.0150" not in rank_bm25(small_tree(), "other data", date(2026, 8, 1))
    assert "8471.50.0160" not in rank_bm25(small_tree(), "other data", date(2026, 1, 15))


# ------------------------------------------------------------------ keyword


def test_rank_keyword_is_the_tree_search_with_the_entry_date():
    from freight_exceptions.tariff_tree import KeywordNavigator, ProductFacts, search

    tree, day = small_tree(), date(2026, 8, 1)
    want = [
        c.code
        for c in search(
            tree,
            ProductFacts("keyboard for data"),
            KeywordNavigator(),
            max_candidates=10,
            as_of=day,
        ).candidates
    ]
    assert rank_keyword(tree, "keyboard for data", day) == want
    assert want and want[0] == "8471.60.1000"


# ------------------------------------------------------------------ top-k


def test_top_k_at_ten_digits_is_exact_match_in_the_first_k():
    ranked = ["a", "b", "c", "d"]
    assert top_k_hit(ranked, "a", 1, 10) and top_k_hit(ranked, "c", 3, 10)
    assert not top_k_hit(ranked, "d", 3, 10) and not top_k_hit([], "a", 3, 10)


def test_six_digit_dedup_counts_groups_not_codes():
    ranked = ["8471.50.0150", "8471.50.0160", "8471.60.1000", "8517.13.0000"]
    assert top_k_hit(ranked, "8517.13.0000", 3, 6)  # groups: 8471.50, 8471.60, 8517.13
    assert not top_k_hit(ranked, "8517.13.0000", 2, 6)
    assert top_k_hit(ranked, "8471.50.0999", 1, 6)


# ------------------------------------------------------------------ evaluate


def test_evaluate_counts_hits_and_unreachable_rulings():
    tree = small_tree()
    rulings = [
        ruling(1, "8471.60.1000", "A keyboard for an automatic data processing machine"),
        ruling(2, "8517.13.0000", "A telephone set, a smartphone", day="2026-02-01"),
        ruling(3, "8471.50.0150", "Other data processing machine", day="2026-08-01"),  # ended
    ]
    rep = evaluate(tree, rulings)
    assert rep["rulings"] == 3
    assert rep["unreachable"] == {"count": 1, "ids": ["N000003"]}
    for m in ("keyword", "bm25"):
        allr = rep["methods"][m]["all"]
        reach = rep["methods"][m]["reachable"]
        assert allr["n"] == 3 and reach["n"] == 2
        assert allr["top1_10"]["hits"] <= reach["top1_10"]["hits"] + 1
        assert reach["top3_10"]["hits"] == 2
    assert rep["methods"]["bm25"]["all"]["top3_10"]["ratio"] == "0.667"
    assert rep["methods"]["bm25"]["reachable"]["top3_10"]["ratio"] == "1.000"


def test_evaluate_lists_top_three_per_ruling_and_no_tokens():
    rep = evaluate(small_tree(), [ruling(1, "8471.60.1000", "keyboard for data processing")])
    row = rep["per_ruling"][0]
    assert row["ruling"] == "N000001" and row["code"] == "8471.60.1000"
    assert row["keyword"][0] == "8471.60.1000" and len(row["bm25"]) <= 3
    assert rep["model_tokens_per_query"] == 0


def test_per_heading_counts_and_small_heading_warning():
    rs = [ruling(i, "8471.60.1000", "keyboard data") for i in range(1, 12)]
    rs += [ruling(20, "8517.13.0000", "smartphone", day="2026-02-01")]
    rep = evaluate(small_tree(), rs)
    assert rep["per_heading"]["8471"]["n"] == 11 and rep["per_heading"]["8517"]["n"] == 1
    md = retrieval.markdown(rep)
    assert "Heading 8517 has only 1 ruling" in md
    assert "Heading 8471 has only" not in md


def test_division_by_zero_gives_n_a_for_an_empty_reachable_set():
    rep = evaluate(small_tree(), [ruling(3, "8471.50.0150", "Other data", day="2026-08-01")])
    assert rep["methods"]["bm25"]["reachable"]["top1_10"]["ratio"] is None


def test_evaluate_is_byte_stable():
    rs = [ruling(1, "8471.60.1000", "keyboard for data processing")]
    a = json.dumps(evaluate(small_tree(), rs), sort_keys=True)
    assert a == json.dumps(evaluate(small_tree(), rs), sort_keys=True)


# ------------------------------------------------------------------ committed data


def test_committed_tree_and_rulings_report_matches_a_fresh_run(tmp_path):
    out = tmp_path / "out"
    assert (
        main(["baselines", "--tree", str(TREE), "--rulings", str(RULINGS), "--out", str(out)]) == 0
    )
    assert (out / "m10_baselines.json").read_bytes() == COMMITTED.read_bytes()
    assert (out / "m10_baselines.md").read_bytes() == (
        ROOT / "results" / "m10_baselines.md"
    ).read_bytes()


def test_committed_report_covers_all_83_rulings_and_states_the_8443_caveat():
    rep = json.loads(COMMITTED.read_text(encoding="utf-8"))
    assert rep["rulings"] == 83 and len(rep["per_ruling"]) == 83
    assert rep["per_heading"]["8443"]["n"] == 5
    md = (ROOT / "results" / "m10_baselines.md").read_text(encoding="utf-8")
    assert "Heading 8443 has only 5 rulings" in md and "D24" in md
    assert rep["unreachable"]["count"] == len(rep["unreachable"]["ids"])


def test_main_refuses_a_broken_rulings_file(tmp_path):
    bad = tmp_path / "r.jsonl"
    bad.write_text("not json\n", encoding="utf-8")
    assert (
        main(["baselines", "--tree", str(TREE), "--rulings", str(bad), "--out", str(tmp_path)]) == 2
    )


def test_tree_loads_for_the_report():
    assert load_tree(TREE).code == "HTS"
