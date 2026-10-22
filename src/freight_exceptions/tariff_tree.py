"""Vectorless (reasoning-based) retrieval over the tariff schedule.

The HTS is a strict tree (Chapter > Heading > Subheading > Statistical suffix).
Instead of chunking it into embeddings, we navigate it top-down like a broker:
at each level a Navigator picks the most relevant children and explains why,
explicit constraint checks (from legal notes) prune impossible branches, and a
small beam allows backtracking. The output is an auditable path, not a
similarity score. Rates are never produced here - they come from RateTable.

Two navigators share one interface:
  * KeywordNavigator - deterministic, offline, used by default and in tests
  * LLMNavigator     - a model behind modelio's `navigate` (rule 15, ADR-026); the prompt is
                       prompts/tree_nav/v1.md, the answer is schema-checked, and every step
                       records its provenance
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Optional, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .modelio import NavBackend, NavRequest

PROMPTS = Path(__file__).resolve().parent.parent.parent / "prompts"
NAV_PROMPT = "tree_nav/v2"
# Most legal-note characters sent in one step; over it, none are sent and the step says so (ADR-027)
NOTE_CHAR_BUDGET = 16000
# Fixed before any run on the CBP rulings; the score is self-reported (ADR-026). Never tune it there.
DEFAULT_MIN_SCORE = 0.5
# Navigator behaviour version, logged on every call. nav-v1 (M11.1): an answer naming more
# children than the beam was a step error. nav-v2 (R4, ADR-027 addendum): keep the top beam.
NAV_VERSION = "nav-v2"

_STOP = {
    "of",
    "the",
    "and",
    "or",
    "for",
    "a",
    "an",
    "in",
    "to",
    "with",
    "whether",
    "not",
    "other",
    "than",
    "those",
    "at",
    "least",
    "one",
    "two",
    "following",
    "types",
    "same",
    "thereof",
    "such",
    "be",
    "by",
    "on",
    "as",
    "its",
    "their",
    "units",
    "unit",
    "use",
    "used",
}


def terms(text: str) -> list[str]:
    """Normalised terms in order, repeats kept (BM25 needs the counts)."""
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in _STOP or len(w) < 3:
            continue
        out.append(w[:-1] if w.endswith("s") and len(w) > 4 else w)  # crude singular
    return out


def tokens(text: str) -> set[str]:
    return set(terms(text))


@dataclass
class Node:
    code: str
    description: str
    keywords: list[str] = field(default_factory=list)
    notes: str = ""
    constraints: dict[str, dict] = field(default_factory=dict)
    legal_notes: list[str] = field(default_factory=list)  # ids into the tree's legal_notes
    valid_from: Optional[date] = None  # inclusive; None = no known start
    valid_to: Optional[date] = None  # inclusive; None = still in force
    children: list["Node"] = field(default_factory=list)

    @staticmethod
    def from_json(obj: dict) -> "Node":
        return Node(
            code=obj["code"],
            description=obj["description"],
            keywords=obj.get("keywords", []),
            notes=obj.get("notes", ""),
            constraints=obj.get("constraints", {}),
            legal_notes=obj.get("legal_notes", []),
            valid_from=_day(obj.get("valid_from")),
            valid_to=_day(obj.get("valid_to")),
            children=[Node.from_json(c) for c in obj.get("children", [])],
        )

    @property
    def is_leaf(self) -> bool:
        return not self.children

    def in_force(self, day: date) -> bool:
        return (self.valid_from is None or self.valid_from <= day) and (
            self.valid_to is None or day <= self.valid_to
        )


def _day(text: Optional[str]) -> Optional[date]:
    return date.fromisoformat(text) if text else None


def load_tree(path: str | Path) -> Node:
    return Node.from_json(json.loads(Path(path).read_text(encoding="utf-8"))["root"])


def load_legal_notes(path: str | Path) -> dict[str, str]:
    return json.loads(Path(path).read_text(encoding="utf-8")).get("legal_notes", {})


@dataclass
class ProductFacts:
    description: str
    attributes: dict[str, Any] = field(default_factory=dict)


def check_constraints(node: Node, facts: ProductFacts) -> tuple[bool, list[str], list[str]]:
    """Returns (passes, reasons_failed, unknown_attributes)."""
    failed, unknown = [], []
    for attr, rule in node.constraints.items():
        if attr not in facts.attributes:
            unknown.append(attr)
            continue
        v = facts.attributes[attr]
        if "equals" in rule and v != rule["equals"]:
            failed.append(f"{attr}={v!r} but {node.code} requires {rule['equals']!r}")
        if "max" in rule and v > rule["max"]:
            failed.append(f"{attr}={v} exceeds max {rule['max']} for {node.code}")
        if "min" in rule and v < rule["min"]:
            failed.append(f"{attr}={v} below min {rule['min']} for {node.code}")
    return (not failed, failed, unknown)


@dataclass
class Choice:
    node: Node
    score: float
    reason: str


@dataclass
class Step:
    """One navigation step: what was offered, what was chosen, and how it was decided."""

    parent: str
    offered: list[str]
    choices: list[Choice]
    dropped: list[tuple[str, float]] = field(default_factory=list)  # (code, score) below min_score
    truncated: list[tuple[str, float]] = field(default_factory=list)  # (code, score) over the beam
    error: Optional[str] = None  # a failed step chooses nothing; it is never guessed
    call: Optional[dict] = None  # provenance of the model call; None for rule navigators
    notes_sent: list[str] = field(default_factory=list)  # legal-note ids in the prompt, not text
    notes_omitted: bool = False  # the offered children's notes were over NOTE_CHAR_BUDGET


class Navigator(Protocol):
    min_score: Optional[float]

    def choose(self, parent: Node, children: list[Node], facts: ProductFacts, k: int) -> Step: ...


class KeywordNavigator:
    """Deterministic relevance: overlap between product tokens and the node's
    official description + curated keywords (the 'node summary')."""

    min_score = None  # no minimum: the M10.1 baseline is unchanged

    def choose(self, parent: Node, children: list[Node], facts: ProductFacts, k: int) -> Step:
        q = tokens(facts.description) | {
            str(a).lower() for a, v in facts.attributes.items() if v is True
        }
        scored = []
        for c in children:
            vocab = tokens(c.description) | {kw.lower() for kw in c.keywords}
            hits = sorted(q & vocab)
            score = len(hits) / (1 + 0.05 * len(vocab))
            reason = (
                f"matched {', '.join(hits)}" if hits else "no term overlap"
            ) + f' (description + node summary) -> "{c.description[:80]}"'
            scored.append(Choice(c, score, reason))
        scored.sort(key=lambda ch: (-ch.score, ch.node.code))
        return Step(parent.code, [c.code for c in children], scored[:k])


class NavChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: str
    score: float = Field(ge=0, le=1)  # self-reported by the model; may be uncalibrated (ADR-026)
    reason: str


class NavAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    choices: list[NavChoice]


def load_nav_prompt(name: str = NAV_PROMPT) -> tuple[str, str]:
    """(template, sha256) of prompts/<name>.md."""
    data = (PROMPTS / f"{name}.md").read_bytes()
    return data.decode("utf-8"), hashlib.sha256(data).hexdigest()


def render_nav_prompt(
    template: str,
    parent: Node,
    children: list[Node],
    facts: ProductFacts,
    k: int,
    notes: str = "",
) -> str:
    """One pass over the placeholders, so product text containing `{k}` is never expanded.
    The product description is the only product input (D26)."""
    values = {
        "parent": f"{parent.code} - {parent.description}",
        "product": facts.description,
        "children": "\n".join(
            f"- {c.code}: {c.description}" + (f" [notes: {c.notes}]" if c.notes else "")
            for c in children
        ),
        "k": str(k),
        "notes": notes or "(none)",
        "schema": json.dumps(NavAnswer.model_json_schema(), sort_keys=True),
    }
    return re.sub(
        r"\{(parent|product|children|k|schema|notes)\}", lambda m: values[m.group(1)], template
    )


class LLMNavigator:
    """A model behind modelio's `navigate`. Its answer must match `NavAnswer` and name only
    offered codes; otherwise the step records an error and chooses nothing. Constraint checks
    are still applied by code before the model is asked."""

    def __init__(
        self,
        backend: NavBackend,
        min_score: float = DEFAULT_MIN_SCORE,
        legal_notes: Optional[dict[str, str]] = None,
    ):
        self.backend = backend
        self.min_score = min_score
        self.legal_notes = legal_notes or {}
        self.template, self.prompt_sha256 = load_nav_prompt()

    def choose(self, parent: Node, children: list[Node], facts: ProductFacts, k: int) -> Step:
        offered = [c.code for c in children]
        note_ids = sorted({i for c in children for i in c.legal_notes})
        missing = [i for i in note_ids if i not in self.legal_notes]
        if missing:
            raise KeyError(f"legal note ids not in the tree's legal_notes: {missing}")
        omitted = sum(len(self.legal_notes[i]) for i in note_ids) > NOTE_CHAR_BUDGET
        sent = [] if omitted else note_ids
        notes = "\n".join(f"[{i}] {self.legal_notes[i]}" for i in sent)
        request = NavRequest(
            prompt_text=render_nav_prompt(self.template, parent, children, facts, k, notes),
            prompt_version=NAV_PROMPT,
            json_schema=NavAnswer.model_json_schema(),
        )
        res = self.backend.navigate(request)  # BackendUnavailable propagates and aborts the run
        call = {
            "backend": res.backend,
            "model": res.model,
            "model_digest": res.model_digest,
            "nav_version": NAV_VERSION,
            "prompt_version": NAV_PROMPT,
            "prompt_sha256": self.prompt_sha256,
            "tokens_in": res.tokens_in,
            "tokens_out": res.tokens_out,
            "seconds": res.seconds,
            "prompt_chars": res.prompt_chars,
            "tokens_in_est": res.tokens_in_est,
            "tokens_in_partial": res.tokens_in_partial,
        }
        step = Step(parent.code, offered, [], call=call, notes_sent=sent, notes_omitted=omitted)
        if res.error:
            step.error = f"backend error: {res.error}"
            return step
        try:
            answer = NavAnswer.model_validate_json(res.text)
        except ValidationError as e:
            step.error = f"answer failed the schema: {e.error_count()} error(s), first: {e.errors()[0]['msg']}"
            return step
        by_code = {c.code: c for c in children}
        seen: set[str] = set()
        for ch in answer.choices:
            if ch.code not in by_code:
                step.error = f"code not offered: {ch.code!r}"
                return step
            if ch.code in seen:
                step.error = f"code named twice: {ch.code!r}"
                return step
            seen.add(ch.code)
        # Weak answers are dropped first; the beam then keeps the model's best, ties by offered order
        order = {c.code: i for i, c in enumerate(children)}
        ranked = sorted(answer.choices, key=lambda ch: (-ch.score, order[ch.code]))
        step.dropped = [(ch.code, ch.score) for ch in ranked if ch.score < self.min_score]
        kept = [ch for ch in ranked if ch.score >= self.min_score]
        step.choices = [Choice(by_code[ch.code], ch.score, ch.reason) for ch in kept[:k]]
        step.truncated = [(ch.code, ch.score) for ch in kept[k:]]
        return step


@dataclass
class Candidate:
    code: str
    description: str
    path: list[tuple[str, str]]  # (code, reason) from root to leaf
    score: float
    unknown_attributes: list[str]


@dataclass
class SearchResult:
    candidates: list[Candidate]
    rejected: list[tuple[str, str]]  # (code, why)
    llm_or_rule_calls: int
    steps: list[Step] = field(default_factory=list)  # one per navigator call, in order


def search(
    root: Node,
    facts: ProductFacts,
    navigator: Optional[Navigator] = None,
    beam: int = 2,
    max_candidates: int = 3,
    as_of: Optional[date] = None,
) -> SearchResult:
    """With `as_of`, nodes not in force on that day are skipped and listed in `rejected`.
    A navigator with a `min_score` drops children scoring below it; a branch with none left
    ends there, so the search can return no candidate (B17)."""
    nav = navigator or KeywordNavigator()
    min_score = getattr(nav, "min_score", None)
    rejected: list[tuple[str, str]] = []
    candidates: list[Candidate] = []
    steps: list[Step] = []
    calls = 0
    # frontier items: (node, path, cumulative score, unknowns)
    frontier: list[tuple[Node, list[tuple[str, str]], float, list[str]]] = [(root, [], 0.0, [])]
    while frontier:
        node, path, acc, unk = frontier.pop(0)
        if node.is_leaf:
            candidates.append(Candidate(node.code, node.description, path, acc, unk))
            continue
        viable = []
        for c in node.children:
            if as_of is not None and not c.in_force(as_of):
                rejected.append((c.code, f"not in force on {as_of.isoformat()}"))
                continue
            ok, why, unknown = check_constraints(c, facts)
            if ok:
                viable.append((c, unknown))
            else:
                rejected.append((c.code, "; ".join(why)))
        if not viable:
            continue
        calls += 1
        step = nav.choose(node, [c for c, _ in viable], facts, beam)
        picks = step.choices
        if min_score is not None:
            step.dropped += [(p.node.code, p.score) for p in picks if p.score < min_score]
            picks = [p for p in picks if p.score >= min_score]
            step.choices = picks
        steps.append(step)
        unknown_map = {c.code: u for c, u in viable}
        for p in picks:
            if p.score <= 0 and len(picks) > 1 and p is not picks[0]:
                continue  # don't expand irrelevant siblings
            frontier.append(
                (
                    p.node,
                    path + [(p.node.code, p.reason)],
                    acc + p.score,
                    unk + unknown_map.get(p.node.code, []),
                )
            )
        frontier.sort(key=lambda t: -t[2])
        frontier = frontier[: beam * 2]
    candidates.sort(key=lambda c: (-c.score, c.code))
    return SearchResult(candidates[:max_candidates], rejected, calls, steps)
