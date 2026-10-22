"""Retrieval baselines (M10.1 ADR-024, M10.2 ADR-025): leaf documents, BM25, vectors with a
fake embedder (no Ollama), ranking, top-k scoring, report."""

import json
import math
from datetime import date
from pathlib import Path

import pytest
import sqlalchemy as sa

from freight_exceptions import retrieval
from freight_exceptions.modelio import BackendError, FakeBackend, hash_vector
from freight_exceptions.retrieval import (
    BM25,
    EmbeddingDrift,
    evaluate,
    leaf_documents,
    leaf_texts,
    load_embed_prompt,
    main,
    rank_bm25,
    rank_keyword,
    rank_vector,
    sync_embeddings,
    top_k_hit,
    vector_rankings,
    without_vector,
)
from freight_exceptions.rulings import Ruling, load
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


# ------------------------------------------------------------------ vector (M10.2, ADR-025)


def test_leaf_texts_are_readable_path_text_with_keywords_for_every_leaf():
    texts = dict(leaf_texts(small_tree()))
    assert texts["8471.60.1000"] == (
        "Machinery > Automatic data processing machines > Keyboards. Keywords: machine"
    )
    assert {"8471.50.0150", "8471.50.0160"} <= texts.keys()  # all dates; ranking filters
    assert "8517/1" not in texts and all("HTS" not in t and "8471" not in t for t in texts.values())


def test_leaf_texts_without_keywords_have_no_keyword_part():
    tree = Node(code="HTS", description="root", children=[leaf("1.1", "Pears")])
    assert leaf_texts(tree) == [("1.1", "Pears")]


def test_embed_prompt_has_the_task_prefixes():
    prompt, sha = load_embed_prompt()
    assert prompt == {"document_prefix": "search_document: ", "query_prefix": "search_query: "}
    assert len(sha) == 64


def test_sync_stores_each_vector_once_and_reuses_it(conn):
    items = leaf_texts(small_tree())
    first = sync_embeddings(conn, "leaf", FakeBackend(), items, "search_document: ")
    again = sync_embeddings(conn, "leaf", FakeBackend(), items, "search_document: ")
    assert (first.new, first.same) == (len(items), 0)
    assert (again.new, again.same) == (0, len(items))
    n = conn.execute(sa.text("SELECT count(*) FROM leaf_embeddings")).scalar_one()
    assert n == len(items)


def test_another_digest_gives_separate_rows(conn):
    items = leaf_texts(small_tree())
    sync_embeddings(conn, "leaf", FakeBackend(), items, "search_document: ")
    other = sync_embeddings(
        conn, "leaf", FakeBackend(embed_digest="other"), items, "search_document: "
    )
    assert other.new == len(items)
    n = conn.execute(sa.text("SELECT count(DISTINCT model_digest) FROM leaf_embeddings"))
    assert n.scalar_one() == 2


def test_documents_get_the_document_prefix_and_queries_the_query_prefix(conn):
    fake = FakeBackend()
    sync_embeddings(conn, "leaf", fake, [("1.1", "Pears")], "search_document: ")
    sync_embeddings(conn, "query", fake, [("N000001", "A pear")], "search_query: ")
    assert [r.text for r in fake.embed_requests] == [
        "search_document: Pears",
        "search_query: A pear",
    ]
    assert {r.prompt_version for r in fake.embed_requests} == {"embed_tariff/v1"}


def test_a_changed_vector_for_the_same_digest_stops_the_run_and_writes_nothing(conn):
    items = leaf_texts(small_tree())
    sync_embeddings(conn, "leaf", FakeBackend(), items, "search_document: ")
    flaky = FakeBackend(embed_fn=lambda t: tuple(x + 0.001 for x in hash_vector(t)))
    with pytest.raises(EmbeddingDrift, match=rf"{len(items)} of {len(items)} vectors differ"):
        sync_embeddings(conn, "leaf", flaky, items + [("9.9", "New")], "search_document: ")
    assert conn.execute(sa.text("SELECT count(*) FROM leaf_embeddings")).scalar_one() == len(items)


def test_drift_report_names_the_largest_difference(conn):
    sync_embeddings(conn, "leaf", FakeBackend(), [("1.1", "Pears")], "search_document: ")
    flaky = FakeBackend(embed_fn=lambda t: (hash_vector(t)[0] + 0.5,) + hash_vector(t)[1:])
    with pytest.raises(EmbeddingDrift, match=r"1\.1.*max difference 0\.5"):
        sync_embeddings(conn, "leaf", flaky, [("1.1", "Pears")], "search_document: ")


def test_a_changed_text_for_a_stored_key_stops_the_run(conn):
    sync_embeddings(conn, "leaf", FakeBackend(), [("1.1", "Pears")], "search_document: ")
    with pytest.raises(EmbeddingDrift, match="text changed"):
        sync_embeddings(conn, "leaf", FakeBackend(), [("1.1", "Apples")], "search_document: ")


def test_a_vector_of_the_wrong_dimension_is_refused(conn):
    short = FakeBackend(embed_fn=lambda t: (1.0, 0.0))
    with pytest.raises(BackendError, match="768"):
        sync_embeddings(conn, "leaf", short, [("1.1", "Pears")], "search_document: ")


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return 1 - dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def test_sql_ranking_equals_python_cosine_ranking_with_ties_by_code(conn):
    tree, day = small_tree(), date(2026, 6, 1)
    items = leaf_texts(tree)
    sync_embeddings(conn, "leaf", FakeBackend(), items, "search_document: ")
    sync_embeddings(conn, "query", FakeBackend(), [("N1", "keyboard")], "search_query: ")
    in_force = [d.code for d in leaf_documents(tree, day)]
    q = hash_vector("search_query: keyboard")
    want = sorted(
        in_force,
        key=lambda c: (_cosine(hash_vector("search_document: " + dict(items)[c]), q), c),
    )
    assert rank_vector(conn, "fake-digest", "N1", in_force) == want


def test_equal_distances_are_ordered_by_code(conn):
    tree = Node(
        code="HTS",
        description="root",
        children=[leaf(f"{n}.{n}", "Same") for n in (7, 5, 8, 3, 6, 4, 9, 1, 2)]
        + [leaf("0.0", "Different")],
    )
    sync_embeddings(conn, "leaf", FakeBackend(), leaf_texts(tree), "search_document: ")
    same = hash_vector("search_document: Same")
    sync_embeddings(conn, "query", FakeBackend(embed_fn=lambda t: same), [("N1", "q")], "")
    codes = [c for c, _ in leaf_texts(tree)]
    assert rank_vector(conn, "fake-digest", "N1", codes)[:9] == [f"{n}.{n}" for n in range(1, 10)]


def test_vector_ranking_only_returns_leaves_in_force_and_of_its_digest(conn):
    tree = small_tree()
    vector = vector_rankings(conn, FakeBackend(), tree, [ruling(1, "8471.50.0160", "Other data")])
    ranked = vector["ranked"]["N000001"]  # ruling date 2026-01-15: 0150 in force, 0160 not yet
    assert "8471.50.0150" in ranked and "8471.50.0160" not in ranked
    assert sorted(ranked) == sorted(d.code for d in leaf_documents(tree, date(2026, 1, 15)))
    assert rank_vector(conn, "another-digest", "N000001", ranked) == []


def test_vector_rankings_record_model_prompt_and_tokens(conn):
    fake = FakeBackend()
    vector = vector_rankings(conn, fake, small_tree(), [ruling(1, "8471.60.1000", "a b c")])
    texts = [r.text for r in fake.embed_requests]
    assert texts[-1] == "search_query: a b c"
    assert all(t.startswith("search_document: ") for t in texts[:-1]) and len(texts) == 5
    m = vector["model"]
    assert m["model_digest"] == "fake-digest" and m["dim"] == 768
    assert m["prompt_version"] == "embed_tariff/v1" and len(m["prompt_sha256"]) == 64
    assert m["query_prefix"] == "search_query: " and m["distance"] == "cosine"
    assert m["embed_tokens_per_query_mean"] == "4.0"  # "search_query: a b c"
    assert m["api_cost_usd"] == "0"
    assert vector["sync"] == {"leaves": {"new": 4, "same": 0}, "queries": {"new": 1, "same": 0}}


def _vector(rulings, codes):
    return {"ranked": {r.ruling: codes for r in rulings}, "model": {"model": "fake"}}


def test_evaluate_with_vector_adds_vector_rows_and_leaves_the_others_unchanged():
    tree = small_tree()
    rs = [ruling(1, "8471.60.1000", "keyboard data"), ruling(2, "8517.13.0000", "smartphone")]
    plain = evaluate(tree, rs)
    both = evaluate(tree, rs, vector=_vector(rs, ["8517.13.0000", "8471.60.1000"]))
    assert both["methods"]["vector"]["all"]["top1_10"]["hits"] == 1
    assert both["methods"]["vector"]["all"]["top3_10"]["hits"] == 2
    assert both["per_ruling"][0]["vector"] == ["8517.13.0000", "8471.60.1000"]
    assert both["per_heading"]["8517"]["vector"]["top1_10"]["hits"] == 1
    assert both["vector_model"] == {"model": "fake"}
    assert without_vector(both) == plain


def test_markdown_with_vector_keeps_every_keyword_and_bm25_line():
    tree = small_tree()
    rs = [ruling(1, "8471.60.1000", "keyboard data")]
    plain = retrieval.markdown(evaluate(tree, rs))
    model = {
        "backend": "fake",
        "model": "m",
        "distance": "cosine",
        "api_cost_usd": "0",
        "model_digest": "0123456789abcdef",
        "dim": 768,
        "backend_version": "9",
        "prompt_version": "embed_tariff/v1",
        "prompt_sha256": "f" * 64,
        "document_prefix": "search_document: ",
        "query_prefix": "search_query: ",
        "embed_tokens_per_query_mean": "4.0",
    }
    md = retrieval.markdown(evaluate(tree, rs, vector={"ranked": {"N000001": []}, "model": model}))

    # everything after the title and the intro line, except the closing sentence that counts methods
    def lines(text):
        return [s for s in text.splitlines()[3:] if s and not s.startswith("Public rulings")]

    kept, body = lines(plain), lines(md)
    assert [s for s in body if s in kept] == kept
    assert all("vector" in s.lower() for s in body if s not in kept)
    assert "how three simple baselines do" in md
    assert "| vector | all | 1 |" in md and "| 8471 | 1 | vector |" in md
    assert "digest `0123456789ab`" in md and "`search_query: `" in md
    assert md.splitlines()[0] == "# M10 - keyword, BM25 and vector baselines"


def _write_with_vector(out):
    rep = evaluate(load_tree(TREE), load(RULINGS)[0])
    rep = json.loads(json.dumps(rep))
    rep["vector_model"] = {
        "backend": "fake",
        "model": "kept",
        "model_digest": "0123456789abcdef",
        "dim": 768,
        "backend_version": "9",
        "prompt_version": "embed_tariff/v1",
        "prompt_sha256": "f" * 64,
        "document_prefix": "search_document: ",
        "query_prefix": "search_query: ",
        "distance": "cosine",
        "embed_tokens_per_query_mean": None,
        "api_cost_usd": "0",
    }
    rep["methods"]["vector"] = rep["methods"]["bm25"]
    for h in rep["per_heading"].values():
        h["vector"] = h["bm25"]
    for r in rep["per_ruling"]:
        r["vector"] = r["bm25"]
    retrieval.write_results(rep, out)
    return rep


def test_baselines_without_vector_keeps_existing_vector_rows(tmp_path, capsys):
    out = tmp_path / "out"
    rep = _write_with_vector(out)
    args = ["baselines", "--tree", str(TREE), "--rulings", str(RULINGS), "--out", str(out)]
    assert main(args) == 0
    assert json.loads((out / "m10_baselines.json").read_text()) == rep
    assert "vector rows kept" in capsys.readouterr().out


def test_baselines_without_vector_drops_vector_rows_when_the_inputs_changed(tmp_path, capsys):
    out = tmp_path / "out"
    _write_with_vector(out)
    stale = json.loads((out / "m10_baselines.json").read_text())
    stale["per_ruling"][0]["bm25"] = ["0000.00.0000"]
    (out / "m10_baselines.json").write_text(json.dumps(stale))
    args = ["baselines", "--tree", str(TREE), "--rulings", str(RULINGS), "--out", str(out)]
    assert main(args) == 0
    assert "vector_model" not in json.loads((out / "m10_baselines.json").read_text())
    assert "vector rows removed" in capsys.readouterr().out


def test_vector_run_needs_the_embedding_settings(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("EMBED_BACKEND", raising=False)
    args = ["baselines", "--tree", str(TREE), "--rulings", str(RULINGS), "--out", str(tmp_path)]
    assert main(args + ["--vector"]) == 2
    assert "EMBED_BACKEND" in capsys.readouterr().out
    assert not (tmp_path / "m10_baselines.json").exists()


# ------------------------------------------------------------------ committed data


def test_a_fresh_keyword_and_bm25_run_equals_the_committed_report_without_vector(tmp_path):
    out = tmp_path / "out"
    assert (
        main(["baselines", "--tree", str(TREE), "--rulings", str(RULINGS), "--out", str(out)]) == 0
    )
    committed = json.loads(COMMITTED.read_text(encoding="utf-8"))
    assert json.loads((out / "m10_baselines.json").read_text()) == without_vector(committed)
    assert (out / "m10_baselines.md").read_text() == retrieval.markdown(without_vector(committed))


def test_committed_markdown_is_rendered_from_the_committed_json():
    committed = json.loads(COMMITTED.read_text(encoding="utf-8"))
    md = (ROOT / "results" / "m10_baselines.md").read_text(encoding="utf-8")
    assert md == retrieval.markdown(committed)
    assert COMMITTED.read_text() == json.dumps(committed, indent=1, sort_keys=True) + "\n"


def test_committed_report_has_all_three_baselines():
    rep = json.loads(COMMITTED.read_text(encoding="utf-8"))
    assert list(rep["methods"]) == ["bm25", "keyword", "vector"]
    assert rep["vector_model"]["dim"] == 768
    assert all(len(r["vector"]) == 3 for r in rep["per_ruling"])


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
