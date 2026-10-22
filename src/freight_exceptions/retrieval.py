"""Retrieval baselines for tariff lookup (M10.1, ADR-024): keyword tree search and flat BM25.

Both rank the leaves of the tariff tree that are in force on the ruling date, from the ruling's
description alone. No model is called, so model tokens per query are 0. The parameters are fixed
before the first run; nothing is tuned on the rulings.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

from .rulings import Ruling, load
from .score import ratio
from .tariff_tree import KeywordNavigator, Node, ProductFacts, load_tree, search, terms

RULE = "retrieval-baselines-v1"
RESULTS_STEM = "m10_baselines"
K1, B = 1.2, 0.75
MAX_RANKED = 10
SMALL_HEADING = 10
METHODS = ("keyword", "bm25")


@dataclass(frozen=True)
class LeafDoc:
    code: str
    terms: list[str]


def leaf_documents(root: Node, as_of: date) -> list[LeafDoc]:
    """One document per leaf in force on `as_of`: descriptions and keywords of every node on its
    path below the root, so a leaf called "Other" still carries its parents' words."""
    out: list[LeafDoc] = []

    def walk(node: Node, path: list[str]) -> None:
        if not node.in_force(as_of):
            return
        words = path + terms(node.description) + [t for k in node.keywords for t in terms(k)]
        if node.is_leaf:
            out.append(LeafDoc(node.code, words))
            return
        for c in node.children:
            walk(c, words)

    for c in root.children:
        walk(c, [])
    return out


class BM25:
    def __init__(self, docs: list[tuple[str, list[str]]], k1: float = K1, b: float = B):
        self.k1, self.b = k1, b
        self.docs = [(code, Counter(t), len(t)) for code, t in docs]
        n = len(self.docs)
        self.avgdl = sum(dl for _, _, dl in self.docs) / n if n else 0.0
        df: Counter[str] = Counter()
        for _, tf, _ in self.docs:
            df.update(tf.keys())
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def scores(self, query: list[str]) -> list[tuple[str, float]]:
        out = []
        for code, tf, dl in self.docs:
            s = 0.0
            for t in sorted(set(query)):
                f = tf.get(t, 0)
                if f:
                    norm = f + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
                    s += self.idf[t] * f * (self.k1 + 1) / norm
            out.append((code, s))
        return out


def rank_bm25(root: Node, description: str, as_of: date) -> list[str]:
    docs = leaf_documents(root, as_of)
    scored = BM25([(d.code, d.terms) for d in docs]).scores(terms(description))
    scored = [(c, s) for c, s in scored if s > 0]
    scored.sort(key=lambda cs: (-cs[1], cs[0]))
    return [c for c, _ in scored[:MAX_RANKED]]


def rank_keyword(root: Node, description: str, as_of: date) -> list[str]:
    res = search(
        root,
        ProductFacts(description),
        KeywordNavigator(),
        max_candidates=MAX_RANKED,
        as_of=as_of,
    )
    return [c.code for c in res.candidates]


def top_k_hit(ranked: list[str], truth: str, k: int, digits: int) -> bool:
    """digits 10: exact code in the first k. digits 6: the first k distinct 6-digit groups."""
    if digits == 10:
        return truth in ranked[:k]
    seen: list[str] = []
    for code in ranked:
        g = code[:7]
        if g not in seen:
            seen.append(g)
    return truth[:7] in seen[:k]


METRICS = (("top1_10", 1, 10), ("top3_10", 3, 10), ("top1_6", 1, 6), ("top3_6", 3, 6))


def _cell(hits: int, n: int) -> dict[str, Any]:
    r = ratio(hits, n)
    return {"hits": hits, "n": n, "ratio": None if r is None else str(r)}


def _counts(rows: list[dict[str, Any]], method: str) -> dict[str, Any]:
    out: dict[str, Any] = {"n": len(rows)}
    for name, k, digits in METRICS:
        hits = sum(top_k_hit(r["ranked"][method], r["code"], k, digits) for r in rows)
        out[name] = _cell(hits, len(rows))
    return out


def evaluate(root: Node, rulings: list[Ruling]) -> dict[str, Any]:
    rows = []
    for r in sorted(rulings, key=lambda x: x.ruling):
        day = date.fromisoformat(r.date)
        reachable = r.hts_code in {d.code for d in leaf_documents(root, day)}
        rows.append(
            {
                "ruling": r.ruling,
                "code": r.hts_code,
                "reachable": reachable,
                "ranked": {
                    "keyword": rank_keyword(root, r.description, day),
                    "bm25": rank_bm25(root, r.description, day),
                },
            }
        )
    reach = [r for r in rows if r["reachable"]]
    headings = sorted({r["code"][:4] for r in rows})
    return {
        "rule": RULE,
        "rulings": len(rows),
        "model_tokens_per_query": 0,
        "parameters": {"bm25_k1": K1, "bm25_b": B, "max_ranked": MAX_RANKED, "keyword_beam": 2},
        "unreachable": {
            "count": len(rows) - len(reach),
            "ids": [r["ruling"] for r in rows if not r["reachable"]],
        },
        "methods": {m: {"all": _counts(rows, m), "reachable": _counts(reach, m)} for m in METHODS},
        "per_heading": {
            h: {
                "n": sum(r["code"][:4] == h for r in rows),
                **{m: _counts([r for r in rows if r["code"][:4] == h], m) for m in METHODS},
            }
            for h in headings
        },
        "per_ruling": [
            {
                "ruling": r["ruling"],
                "code": r["code"],
                "reachable": r["reachable"],
                "keyword": r["ranked"]["keyword"][:3],
                "bm25": r["ranked"]["bm25"][:3],
            }
            for r in rows
        ],
    }


def _pct(cell: dict[str, Any]) -> str:
    return f"{cell['hits']}/{cell['n']} ({cell['ratio'] or 'n/a'})"


def markdown(rep: dict[str, Any]) -> str:
    lines = [
        "# M10.1 - keyword and BM25 baselines",
        "",
        f"Rule `{rep['rule']}`: {rep['rulings']} CBP rulings (description only) against the leaves "
        "in force on the ruling date. No model is called; model tokens per query: 0. "
        f"BM25 k1={rep['parameters']['bm25_k1']}, b={rep['parameters']['bm25_b']}, not tuned.",
        "",
        "## Accuracy",
        "",
        "| Method | Set | Rulings | Top-1 (10 digits) | Top-3 (10 digits) | Top-1 (6 digits) | Top-3 (6 digits) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for m in METHODS:
        for label, key in (("all", "all"), ("reachable", "reachable")):
            c = rep["methods"][m][key]
            lines.append(
                f"| {m} | {label} | {c['n']} | {_pct(c['top1_10'])} | {_pct(c['top3_10'])} | "
                f"{_pct(c['top1_6'])} | {_pct(c['top3_6'])} |"
            )
    u = rep["unreachable"]
    lines += [
        "",
        f"Reachable means the ruling's code is a leaf in force on the ruling date. Rulings whose "
        f"code is not reachable: {u['count']}"
        + (f" ({', '.join(u['ids'])})." if u["ids"] else "."),
        "",
        "## Per heading",
        "",
        "| Heading | Rulings | Method | Top-1 (10) | Top-3 (10) | Top-1 (6) | Top-3 (6) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for h, v in rep["per_heading"].items():
        for m in METHODS:
            c = v[m]
            lines.append(
                f"| {h} | {v['n']} | {m} | {_pct(c['top1_10'])} | {_pct(c['top3_10'])} | "
                f"{_pct(c['top1_6'])} | {_pct(c['top3_6'])} |"
            )
    lines.append("")
    for h, v in rep["per_heading"].items():
        if v["n"] < SMALL_HEADING:
            word = "ruling" if v["n"] == 1 else "rulings"
            lines.append(
                f"Heading {h} has only {v['n']} {word}, so its numbers are not meaningful on "
                "their own (D24)."
            )
    lines += [
        "",
        "Public rulings and the public HTS only; the numbers say how two simple baselines do on "
        "this set, not how a broker would.",
        "",
    ]
    return "\n".join(lines)


def write_results(rep: dict[str, Any], out: str | Path) -> tuple[Path, Path]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    j, md = out / f"{RESULTS_STEM}.json", out / f"{RESULTS_STEM}.md"
    j.write_bytes((json.dumps(rep, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    md.write_bytes(markdown(rep).encode("utf-8"))
    return j, md


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Keyword and BM25 tariff retrieval baselines")
    ap.add_argument("command", choices=["baselines"])
    ap.add_argument("--tree", default="data/tariff_tree_subset.json")
    ap.add_argument("--rulings", default="data/rulings/cbp_v1.jsonl")
    ap.add_argument("--out", default="results")
    args = ap.parse_args(argv)
    try:
        records, errors = load(Path(args.rulings))
    except Exception as e:  # missing file
        print(f"error: {e}")
        return 2
    if errors:
        print("\n".join(f"error: {e}" for e in errors[:10]))
        return 2
    rep = evaluate(load_tree(args.tree), records)
    j, md = write_results(rep, args.out)
    for m in METHODS:
        for key in ("all", "reachable"):
            c = rep["methods"][m][key]
            print(
                f"{m:<8} {key:<9} n={c['n']:<3} top1 {c['top1_10']['ratio'] or 'n/a'} "
                f"top3 {c['top3_10']['ratio'] or 'n/a'} (10 digits)  "
                f"top1 {c['top1_6']['ratio'] or 'n/a'} top3 {c['top3_6']['ratio'] or 'n/a'} (6 digits)"
            )
    print(f"unreachable rulings: {rep['unreachable']['count']}")
    print(f"wrote {j} and {md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
