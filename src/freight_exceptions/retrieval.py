"""Retrieval baselines for tariff lookup: keyword tree search and flat BM25 (M10.1, ADR-024),
and vector search (M10.2, ADR-025).

All rank the leaves of the tariff tree that are in force on the ruling date, from the ruling's
description alone. Keyword and BM25 call no model, so their model tokens per query are 0. The
vector baseline embeds through `modelio` and ranks in pgvector by cosine distance. The parameters
are fixed before the first run; nothing is tuned on the rulings.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import struct
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Optional

import sqlalchemy as sa

from .modelio import BackendError, EmbedBackend, EmbedRequest, api_cost_usd, get_embed_backend
from .orm import VECTOR_DIM
from .rulings import Ruling, load
from .score import ratio
from .settings import DbSettings, SettingsError
from .tariff_tree import KeywordNavigator, Node, ProductFacts, load_tree, search, terms

RULE = "retrieval-baselines-v1"
RESULTS_STEM = "m10_baselines"
K1, B = 1.2, 0.75
MAX_RANKED = 10
SMALL_HEADING = 10
METHODS = ("keyword", "bm25")
ALL_METHODS = METHODS + ("vector",)
EMBED_PROMPT = "embed_tariff/v1"
PROMPTS = Path(__file__).resolve().parent.parent.parent / "prompts"
EMBED_TABLES = {"leaf": ("leaf_embeddings", "code"), "query": ("query_embeddings", "ruling")}
DRIFT_IDS_SHOWN = 5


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


# ------------------------------------------------------------------ vector (ADR-025)


class EmbeddingDrift(Exception):
    """A stored vector or text differs from a fresh one under the same model digest."""


def load_embed_prompt() -> tuple[dict[str, str], str]:
    """(prefixes, sha256) of prompts/embed_tariff/v1.json."""
    raw = (PROMPTS / f"{EMBED_PROMPT}.json").read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def leaf_texts(root: Node) -> list[tuple[str, str]]:
    """(code, readable text) for every leaf of the tree, whatever its dates; ranking filters by
    date. Path descriptions below the root joined by " > ", then the path's curated keywords."""
    out: list[tuple[str, str]] = []

    def walk(node: Node, descs: list[str], kws: list[str]) -> None:
        descs, kws = descs + [node.description], kws + list(node.keywords)
        if node.is_leaf:
            text = " > ".join(descs) + (f". Keywords: {', '.join(kws)}" if kws else "")
            out.append((node.code, text))
            return
        for c in node.children:
            walk(c, descs, kws)

    for c in root.children:
        walk(c, [], [])
    codes = [c for c, _ in out]
    if len(set(codes)) != len(codes):
        raise ValueError("leaf codes are not unique")
    return out


def _f32(vec: tuple[float, ...] | list[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def _literal(vec: tuple[float, ...]) -> str:
    return "[" + ",".join(repr(x) for x in vec) + "]"


@dataclass(frozen=True)
class SyncReport:
    new: int
    same: int
    model: str
    model_digest: str
    tokens: tuple[Optional[int], ...]


def sync_embeddings(
    conn: sa.Connection,
    kind: str,
    backend: EmbedBackend,
    items: list[tuple[str, str]],
    prefix: str,
) -> SyncReport:
    """Embed every item again and compare it with the vector stored under the same digest.
    A difference stops the run before any insert (EmbeddingDrift); nothing is rounded or
    overwritten. Missing rows are inserted."""
    table, key = EMBED_TABLES[kind]
    fresh = []
    for k, text in items:
        res = backend.embed(EmbedRequest(text=prefix + text, prompt_version=EMBED_PROMPT))
        if res.dim != VECTOR_DIM:
            raise BackendError(f"expected {VECTOR_DIM} dimensions, got {res.dim}")
        sha = hashlib.sha256((prefix + text).encode()).hexdigest()
        fresh.append((k, sha, res))
    digests = {r.model_digest for _, _, r in fresh}
    if len(digests) > 1:
        raise BackendError(f"the model digest changed during the run: {sorted(digests)}")
    if not fresh:
        return SyncReport(0, 0, "", "", ())
    digest, model = fresh[0][2].model_digest, fresh[0][2].model
    stored = {
        row[0]: (row[1], json.loads(row[2]))
        for row in conn.execute(
            sa.text(
                f"SELECT {key}, text_sha256, embedding::text FROM {table} "
                f"WHERE model_digest = :d AND {key} = ANY(:keys)"
            ),
            {"d": digest, "keys": [k for k, _, _ in fresh]},
        )
    }
    changed_text, differ, max_diff = [], [], 0.0
    for k, sha, res in fresh:
        if k not in stored:
            continue
        old_sha, old_vec = stored[k]
        if old_sha != sha:
            changed_text.append(k)
        elif _f32(old_vec) != _f32(res.vector):
            differ.append(k)
            new32 = struct.unpack(f"<{res.dim}f", _f32(res.vector))
            max_diff = max(max_diff, max(abs(a - b) for a, b in zip(old_vec, new32, strict=True)))
    if changed_text:
        raise EmbeddingDrift(
            f"{kind}: text changed for {len(changed_text)} stored keys under digest "
            f"{digest[:12]}: {', '.join(changed_text[:DRIFT_IDS_SHOWN])}"
        )
    if differ:
        raise EmbeddingDrift(
            f"{kind}: {len(differ)} of {len(stored)} vectors differ from the stored ones under "
            f"digest {digest[:12]} ({', '.join(differ[:DRIFT_IDS_SHOWN])}); "
            f"max difference {max_diff:.6g}"
        )
    new = [(k, sha, res) for k, sha, res in fresh if k not in stored]
    if new:
        conn.execute(
            sa.text(
                f"INSERT INTO {table} ({key}, model_digest, model, dim, text_sha256, embedding) "
                "VALUES (:k, :d, :m, :dim, :sha, CAST(:v AS vector))"
            ),
            [
                {
                    "k": k,
                    "d": digest,
                    "m": model,
                    "dim": res.dim,
                    "sha": sha,
                    "v": _literal(res.vector),
                }
                for k, sha, res in new
            ],
        )
    return SyncReport(
        len(new), len(fresh) - len(new), model, digest, tuple(r.tokens_in for _, _, r in fresh)
    )


def rank_vector(conn: sa.Connection, digest: str, ruling: str, codes: list[str]) -> list[str]:
    """Leaves among `codes` nearest to the ruling's stored query vector: cosine distance, ties
    broken by code, exact scan."""
    rows = conn.execute(
        sa.text(
            "SELECT l.code FROM leaf_embeddings l JOIN query_embeddings q "
            "ON q.model_digest = l.model_digest "
            "WHERE l.model_digest = :d AND q.ruling = :r AND l.code = ANY(:codes) "
            "ORDER BY l.embedding <=> q.embedding, l.code LIMIT :k"
        ),
        {"d": digest, "r": ruling, "codes": codes, "k": MAX_RANKED},
    )
    return [r[0] for r in rows]


def _mean(values: tuple[Optional[int], ...]) -> Optional[str]:
    if not values or any(v is None for v in values):
        return None
    mean = Decimal(sum(values)) / len(values)  # type: ignore[arg-type]
    return str(mean.quantize(Decimal("0.1"), ROUND_HALF_UP))


def vector_rankings(
    conn: sa.Connection, backend: EmbedBackend, root: Node, rulings: list[Ruling]
) -> dict[str, Any]:
    prompt, prompt_sha = load_embed_prompt()
    leaves = sync_embeddings(conn, "leaf", backend, leaf_texts(root), prompt["document_prefix"])
    queries = sync_embeddings(
        conn,
        "query",
        backend,
        [(r.ruling, r.description) for r in rulings],
        prompt["query_prefix"],
    )
    if leaves.model_digest != queries.model_digest:
        raise BackendError("leaf and query vectors come from different model digests")
    ranked = {
        r.ruling: rank_vector(
            conn,
            queries.model_digest,
            r.ruling,
            [d.code for d in leaf_documents(root, date.fromisoformat(r.date))],
        )
        for r in rulings
    }
    cfg = backend.embed_config()
    return {
        "ranked": ranked,
        "model": {
            "backend": backend.name,
            "model": queries.model,
            "model_digest": queries.model_digest,
            "dim": VECTOR_DIM,
            "backend_version": cfg["backend_version"],
            "prompt_version": EMBED_PROMPT,
            "prompt_sha256": prompt_sha,
            "document_prefix": prompt["document_prefix"],
            "query_prefix": prompt["query_prefix"],
            "distance": "cosine",
            "embed_tokens_per_query_mean": _mean(queries.tokens),
            "api_cost_usd": api_cost_usd(backend)[0],
        },
        "sync": {
            "leaves": {"new": leaves.new, "same": leaves.same},
            "queries": {"new": queries.new, "same": queries.same},
        },
    }


def without_vector(rep: dict[str, Any]) -> dict[str, Any]:
    """The report as keyword and BM25 alone would write it."""
    out = copy.deepcopy(rep)
    out.pop("vector_model", None)
    out["methods"].pop("vector", None)
    for h in out["per_heading"].values():
        h.pop("vector", None)
    for r in out["per_ruling"]:
        r.pop("vector", None)
    return out


def _vector_part(rep: dict[str, Any]) -> dict[str, Any]:
    return {
        "vector_model": rep["vector_model"],
        "methods": rep["methods"]["vector"],
        "per_heading": {h: v["vector"] for h, v in rep["per_heading"].items()},
        "per_ruling": [r["vector"] for r in rep["per_ruling"]],
    }


def _with_vector_part(rep: dict[str, Any], part: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(rep)
    out["vector_model"] = part["vector_model"]
    out["methods"]["vector"] = part["methods"]
    for h, v in out["per_heading"].items():
        v["vector"] = part["per_heading"][h]
    for r, ranked in zip(out["per_ruling"], part["per_ruling"], strict=True):
        r["vector"] = ranked
    return out


# ------------------------------------------------------------------ scoring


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


def evaluate(
    root: Node, rulings: list[Ruling], vector: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    """`vector` is the output of `vector_rankings` (or the same shape): when given, vector rows
    are added; the keyword and BM25 parts are the same either way."""
    methods = ALL_METHODS if vector else METHODS
    rows = []
    for r in sorted(rulings, key=lambda x: x.ruling):
        day = date.fromisoformat(r.date)
        reachable = r.hts_code in {d.code for d in leaf_documents(root, day)}
        ranked = {
            "keyword": rank_keyword(root, r.description, day),
            "bm25": rank_bm25(root, r.description, day),
        }
        if vector:
            ranked["vector"] = vector["ranked"][r.ruling]
        rows.append(
            {"ruling": r.ruling, "code": r.hts_code, "reachable": reachable, "ranked": ranked}
        )
    reach = [r for r in rows if r["reachable"]]
    headings = sorted({r["code"][:4] for r in rows})
    rep = {
        "rule": RULE,
        "rulings": len(rows),
        "model_tokens_per_query": 0,
        "parameters": {"bm25_k1": K1, "bm25_b": B, "max_ranked": MAX_RANKED, "keyword_beam": 2},
        "unreachable": {
            "count": len(rows) - len(reach),
            "ids": [r["ruling"] for r in rows if not r["reachable"]],
        },
        "methods": {m: {"all": _counts(rows, m), "reachable": _counts(reach, m)} for m in methods},
        "per_heading": {
            h: {
                "n": sum(r["code"][:4] == h for r in rows),
                **{m: _counts([r for r in rows if r["code"][:4] == h], m) for m in methods},
            }
            for h in headings
        },
        "per_ruling": [
            {
                "ruling": r["ruling"],
                "code": r["code"],
                "reachable": r["reachable"],
                **{m: r["ranked"][m][:3] for m in methods},
            }
            for r in rows
        ],
    }
    if vector:
        rep["vector_model"] = vector["model"]
    return rep


def _pct(cell: dict[str, Any]) -> str:
    return f"{cell['hits']}/{cell['n']} ({cell['ratio'] or 'n/a'})"


def _vector_paragraph(m: dict[str, Any]) -> str:
    tokens = m["embed_tokens_per_query_mean"]
    return (
        f"Vector baseline (ADR-025): model `{m['model']}` (backend {m['backend']} "
        f"{m['backend_version']}), digest `{m['model_digest'][:12]}`, {m['dim']} dimensions; "
        f"prompt `{m['prompt_version']}` (sha256 `{m['prompt_sha256'][:12]}`), document prefix "
        f"`{m['document_prefix']}`, query prefix `{m['query_prefix']}`; {m['distance']} distance in "
        f"pgvector, exact scan, ties by code; embed tokens per query (mean): "
        f"{tokens if tokens is not None else 'n/a'}; API cost {m['api_cost_usd']} USD (local). "
        "The prefixes, leaf texts and distance were fixed before the first run; nothing is tuned."
    )


def markdown(rep: dict[str, Any]) -> str:
    methods = ALL_METHODS if "vector" in rep["methods"] else METHODS
    if "vector" in methods:
        title = "# M10 - keyword, BM25 and vector baselines"
        intro = (
            f"Rule `{rep['rule']}`: {rep['rulings']} CBP rulings (description only) against the "
            "leaves in force on the ruling date. Keyword and BM25 call no model (model tokens per "
            f"query: 0). BM25 k1={rep['parameters']['bm25_k1']}, b={rep['parameters']['bm25_b']}, "
            "not tuned."
        )
    else:
        title = "# M10.1 - keyword and BM25 baselines"
        intro = (
            f"Rule `{rep['rule']}`: {rep['rulings']} CBP rulings (description only) against the "
            "leaves in force on the ruling date. No model is called; model tokens per query: 0. "
            f"BM25 k1={rep['parameters']['bm25_k1']}, b={rep['parameters']['bm25_b']}, not tuned."
        )
    lines = [
        title,
        "",
        intro,
        "",
        "## Accuracy",
        "",
        "| Method | Set | Rulings | Top-1 (10 digits) | Top-3 (10 digits) | Top-1 (6 digits) | Top-3 (6 digits) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for m in methods:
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
    ]
    if "vector" in methods:
        lines += ["", _vector_paragraph(rep["vector_model"])]
    lines += [
        "",
        "## Per heading",
        "",
        "| Heading | Rulings | Method | Top-1 (10) | Top-3 (10) | Top-1 (6) | Top-3 (6) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for h, v in rep["per_heading"].items():
        for m in methods:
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
    count = "three" if "vector" in methods else "two"
    lines += [
        "",
        f"Public rulings and the public HTS only; the numbers say how {count} simple baselines do "
        "on this set, not how a broker would.",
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


def _read_report(path: Path) -> Optional[dict[str, Any]]:
    try:
        rep = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rep if isinstance(rep, dict) and "methods" in rep else None


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Keyword, BM25 and vector tariff retrieval baselines")
    ap.add_argument("command", choices=["baselines"])
    ap.add_argument("--tree", default="data/tariff_tree_subset.json")
    ap.add_argument("--rulings", default="data/rulings/cbp_v1.jsonl")
    ap.add_argument("--out", default="results")
    ap.add_argument(
        "--vector",
        action="store_true",
        help="also run the vector baseline (needs Postgres and the embedding backend)",
    )
    args = ap.parse_args(argv)
    try:
        records, errors = load(Path(args.rulings))
    except Exception as e:  # missing file
        print(f"error: {e}")
        return 2
    if errors:
        print("\n".join(f"error: {e}" for e in errors[:10]))
        return 2
    tree = load_tree(args.tree)
    if args.vector:
        try:
            backend = get_embed_backend(os.environ)
            engine = sa.create_engine(DbSettings.from_env().sqlalchemy_url)
        except SettingsError as e:
            print(f"error: {e}")
            return 2
        try:
            with engine.begin() as conn:  # a failed run rolls back every insert
                vector = vector_rankings(conn, backend, tree, records)
        except EmbeddingDrift as e:
            print(f"error: same model digest, different result: {e}")
            print("nothing was written; this is a problem to fix, not to round away")
            return 4
        except BackendError as e:
            print(f"error: embedding backend: {e}")
            return 3
        finally:
            engine.dispose()
        rep = evaluate(tree, records, vector=vector)
        print(f"embedded: {json.dumps(vector['sync'], sort_keys=True)}")
    else:
        rep = evaluate(tree, records)
        old = _read_report(Path(args.out) / f"{RESULTS_STEM}.json")
        if old and "vector_model" in old:
            if without_vector(old) == rep:
                rep = _with_vector_part(rep, _vector_part(old))
                print("vector rows kept (keyword and BM25 inputs unchanged)")
            else:
                print(
                    "vector rows removed (keyword or BM25 rows changed); run make baselines-vector"
                )
    j, md = write_results(rep, args.out)
    for m in ALL_METHODS if "vector" in rep["methods"] else METHODS:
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
