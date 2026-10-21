"""The one model interface (CLAUDE.md rule 15, ADR-016, ADR-017).

Every model call goes through `get_backend(env).extract(request)`. Backend, provider and
model names live only in this module and in environment variables:

    EXTRACT_BACKEND    ollama | tesseract | anthropic | fake
    EXTRACT_TIMEOUT_S  per-page timeout in seconds (no retries, rule 5)
    EXTRACT_SEED       fixed sampling seed (where the backend supports one)
    OLLAMA_URL, OLLAMA_MODEL, OLLAMA_NUM_CTX
    OLLAMA_PREFILL_EMPTY_THINK=1   for thinking models that ignore `think: false`
    ANTHROPIC_ENABLED=1, ANTHROPIC_API_KEY, ANTHROPIC_MODEL   (off by default)

A request carries only the page image and the prompt. A backend returns raw text; schema
validation happens in `extract.py`. A timeout or transport error is returned as `error`
and is never retried."""

from __future__ import annotations

import base64
import json
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional, Protocol

from .render import LABELS
from .settings import SettingsError, _required

BACKENDS = ("ollama", "tesseract", "anthropic", "fake")
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
MAX_OUTPUT_TOKENS = 2048
# An empty think block as the start of the answer: some thinking models (seen with a Qwen3-VL
# tag in Ollama) ignore `think: false`, think until the context is full and return no content.
EMPTY_THINK = "<think>\n\n</think>\n\n"


class BackendTimeout(Exception):
    pass


class BackendError(Exception):
    pass


class BackendUnavailable(BackendError):
    """The backend cannot be reached or answers HTTP 5xx. Aborts a run (ADR-022); never a page error."""


@dataclass(frozen=True)
class PageRequest:
    image_png: bytes
    doc_type: str
    fields: tuple[str, ...]
    prompt_text: str
    prompt_version: str
    json_schema: dict


@dataclass(frozen=True)
class RawPageResult:
    text: str
    backend: str
    model: str
    model_digest: str
    seconds: str
    error: Optional[str] = None
    thinking_leaked: bool = False
    bbox_units: Optional[str] = None  # set when the backend knows its box units
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None


class Backend(Protocol):
    name: str

    def extract(self, request: PageRequest) -> RawPageResult: ...

    def run_config(self) -> dict: ...


LOCAL_BACKENDS = ("ollama", "tesseract", "fake")


def api_cost_usd(backend: Backend | str) -> tuple[str, str]:
    """(API cost as a Decimal string or "n/a", basis); takes a backend or its name.
    No price is invented (rule 1)."""
    if backend_name(backend) in LOCAL_BACKENDS:
        return "0", "local backend, no API charge"
    return "n/a", "no price table for this backend"


def backend_name(backend: Backend | str) -> str:
    return backend if isinstance(backend, str) else backend.name


# ---------------------------------------------------------------- transport


Transport = Callable[[str, str, Optional[bytes], Mapping[str, str], float], bytes]


def http_transport(
    method: str, url: str, body: Optional[bytes], headers: Mapping[str, str], timeout: float
) -> bytes:
    req = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except (TimeoutError, socket.timeout) as e:
        raise BackendTimeout(f"timed out after {timeout}s") from e
    except urllib.error.HTTPError as e:
        message = f"HTTP {e.code}: {e.read()[:300]!r}"
        raise (BackendUnavailable if e.code >= 500 else BackendError)(message) from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise BackendTimeout(f"timed out after {timeout}s") from e
        raise BackendUnavailable(f"connection failed: {e.reason}") from e


def _seconds(start: float) -> str:
    return str(Decimal(str(time.perf_counter() - start)).quantize(Decimal("0.001"), ROUND_HALF_UP))


def _positive_int(env: Mapping[str, str], name: str) -> int:
    text = _required(env, name)
    try:
        value = int(text)
    except ValueError:
        raise SettingsError(f"{name} must be an integer, got {text!r}") from None
    if value <= 0:
        raise SettingsError(f"{name} must be positive, got {value}")
    return value


def _flag(env: Mapping[str, str], name: str) -> bool:
    text = _required(env, name)
    if text not in ("0", "1"):
        raise SettingsError(f"{name} must be 0 or 1, got {text!r}")
    return text == "1"


# ---------------------------------------------------------------- Ollama


@dataclass
class OllamaBackend:
    url: str
    model: str
    timeout_s: int
    seed: int
    num_ctx: int
    prefill_empty_think: bool = False
    transport: Transport = http_transport
    name: str = "ollama"
    _digest: Optional[str] = field(default=None, repr=False)

    def digest(self) -> str:
        if self._digest is None:
            raw = self.transport("GET", f"{self.url}/api/tags", None, {}, self.timeout_s)
            for m in json.loads(raw)["models"]:
                if m["name"] == self.model:
                    self._digest = m["digest"]
                    break
            else:
                raise BackendError(f"model {self.model!r} is not pulled on {self.url}")
        return self._digest

    def run_config(self) -> dict:
        raw = self.transport("GET", f"{self.url}/api/version", None, {}, self.timeout_s)
        return {
            "model": self.model,
            "num_ctx": self.num_ctx,
            "prefill_empty_think": self.prefill_empty_think,
            "seed": self.seed,
            "timeout_s": self.timeout_s,
            "backend_version": json.loads(raw)["version"],
        }

    def payload(self, request: PageRequest) -> dict:
        messages = [
            {
                "role": "user",
                "content": request.prompt_text,
                "images": [base64.b64encode(request.image_png).decode("ascii")],
            }
        ]
        if self.prefill_empty_think:
            messages.append({"role": "assistant", "content": EMPTY_THINK})
        return {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,
            "format": request.json_schema,
            "options": {
                "temperature": 0,
                "seed": self.seed,
                "num_ctx": self.num_ctx,
                "num_predict": MAX_OUTPUT_TOKENS,
            },
        }

    def extract(self, request: PageRequest) -> RawPageResult:
        digest = self.digest()
        body = json.dumps(self.payload(request)).encode()
        start = time.perf_counter()
        base = dict(backend=self.name, model=self.model, model_digest=digest)
        try:
            raw = self.transport(
                "POST",
                f"{self.url}/api/chat",
                body,
                {"Content-Type": "application/json"},
                self.timeout_s,
            )
        except BackendUnavailable:
            raise
        except (BackendTimeout, BackendError) as e:
            return RawPageResult(text="", seconds=_seconds(start), error=str(e), **base)
        seconds = _seconds(start)
        resp = json.loads(raw)
        message = resp.get("message", {})
        if resp.get("done_reason") == "length":
            return RawPageResult(
                text=message.get("content", ""),
                seconds=seconds,
                error=f"output cut at {MAX_OUTPUT_TOKENS} tokens or the context limit",
                thinking_leaked=bool(message.get("thinking")),
                **base,
            )
        return RawPageResult(
            text=message.get("content", ""),
            seconds=seconds,
            thinking_leaked=bool(message.get("thinking")),
            tokens_in=resp.get("prompt_eval_count"),
            tokens_out=resp.get("eval_count"),
            **base,
        )


# ---------------------------------------------------------------- Anthropic (off by default)


@dataclass
class AnthropicBackend:
    api_key: str = field(repr=False)
    model: str
    timeout_s: int
    transport: Transport = http_transport
    name: str = "anthropic"

    def run_config(self) -> dict:
        return {
            "model": self.model,
            "timeout_s": self.timeout_s,
            "backend_version": ANTHROPIC_VERSION,
        }

    def payload(self, request: PageRequest) -> dict:
        image = base64.b64encode(request.image_png).decode("ascii")
        return {
            "model": self.model,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "temperature": 0,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/png", "data": image},
                        },
                        {"type": "text", "text": request.prompt_text},
                    ],
                }
            ],
        }

    def extract(self, request: PageRequest) -> RawPageResult:
        body = json.dumps(self.payload(request)).encode()
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
        }
        start = time.perf_counter()
        base = dict(backend=self.name, model=self.model)
        try:
            raw = self.transport("POST", ANTHROPIC_URL, body, headers, self.timeout_s)
        except BackendUnavailable:
            raise
        except (BackendTimeout, BackendError) as e:
            return RawPageResult(
                text="", model_digest="", seconds=_seconds(start), error=str(e), **base
            )
        seconds = _seconds(start)
        resp = json.loads(raw)
        text = "".join(b.get("text", "") for b in resp.get("content", []) if b["type"] == "text")
        usage = resp.get("usage", {})
        return RawPageResult(
            text=text,
            model_digest=resp.get("model", ""),
            seconds=seconds,
            tokens_in=usage.get("input_tokens"),
            tokens_out=usage.get("output_tokens"),
            **base,
        )


# ---------------------------------------------------------------- Tesseract baseline

Runner = Callable[[list[str], bytes, float], str]


def subprocess_runner(args: list[str], stdin: bytes, timeout: float) -> str:
    try:
        done = subprocess.run(args, input=stdin, capture_output=True, timeout=timeout, check=True)
    except subprocess.TimeoutExpired as e:
        raise BackendTimeout(f"timed out after {timeout}s") from e
    except FileNotFoundError as e:
        raise BackendError(f"{args[0]} is not installed") from e
    except subprocess.CalledProcessError as e:
        raise BackendError(f"{args[0]} failed: {e.stderr[:300]!r}") from e
    return done.stdout.decode("utf-8", "replace")


@dataclass(frozen=True)
class Word:
    text: str
    x0: int
    y0: int
    x1: int
    y1: int
    conf: Decimal
    line: tuple[int, int, int]


def parse_tsv(tsv: str) -> list[Word]:
    words = []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
            continue
        left, top, width, height = (int(c) for c in cols[6:10])
        words.append(
            Word(
                text=cols[11].strip(),
                x0=left,
                y0=top,
                x1=left + width,
                y1=top + height,
                conf=Decimal(cols[10]),
                line=(int(cols[2]), int(cols[3]), int(cols[4])),
            )
        )
    return words


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


SAME_LINE_GAP = 80  # px between value words on one line
BELOW_REACH = 90  # px from the label's bottom to the value's top
COLUMN_SLACK = 60  # px a value may start left or right of its label


def _find_labels(words: list[Word]) -> dict[str, list[Word]]:
    """Label name -> the words that spell it (first match in reading order)."""
    found: dict[str, list[Word]] = {}
    for name, label in sorted(LABELS.items(), key=lambda kv: -len(kv[1].split())):
        tokens = [_key(t) for t in label.split()]
        used = {id(w) for ws in found.values() for w in ws}
        for i in range(len(words) - len(tokens) + 1):
            run = words[i : i + len(tokens)]
            if any(id(w) in used for w in run) or not all(_same_line(w, run[0]) for w in run):
                continue
            if [_key(w.text) for w in run] == tokens:
                found[name] = run
                break
    return found


def _contiguous(cands: list[Word], gap: int) -> list[Word]:
    out: list[Word] = []
    for w in sorted(cands, key=lambda w: w.x0):
        if out and w.x0 - out[-1].x1 > gap:
            break
        out.append(w)
    return out


def _same_line(a: Word, b: Word) -> bool:
    """Vertical centres within half a word height: one printed line, whatever the OCR blocks."""
    return abs((a.y0 + a.y1) - (b.y0 + b.y1)) <= max(a.y1 - a.y0, b.y1 - b.y0)


def rules_extract(words: list[Word], fields: tuple[str, ...]) -> dict:
    labels = _find_labels(words)
    label_ids = {id(w) for ws in labels.values() for w in ws}
    result = {}
    for name in fields:
        value_words: list[Word] = []
        run = labels.get(name)
        if run:
            lx0, lx1, ly1 = run[0].x0, run[-1].x1, max(w.y1 for w in run)
            right = [w for w in words if _same_line(w, run[0]) and w.x0 > lx1]
            for w in sorted(right, key=lambda w: w.x0):
                if id(w) in label_ids:
                    break
                value_words.append(w)
            value_words = _contiguous(value_words, SAME_LINE_GAP)
            if not value_words:
                below = [
                    w
                    for w in words
                    if id(w) not in label_ids
                    and ly1 < w.y0 <= ly1 + BELOW_REACH
                    and w.x0 >= lx0 - COLUMN_SLACK
                ]
                if below:
                    first = min(below, key=lambda w: (w.y0, w.x0))
                    line_words = [w for w in below if _same_line(w, first)]
                    start = min(line_words, key=lambda w: w.x0)
                    if start.x0 <= lx0 + COLUMN_SLACK:
                        value_words = _contiguous(line_words, SAME_LINE_GAP)
        if value_words:
            conf = sum(w.conf for w in value_words) / len(value_words) / 100
            result[name] = {
                "value": " ".join(w.text for w in value_words),
                "bbox": [
                    min(w.x0 for w in value_words),
                    min(w.y0 for w in value_words),
                    max(w.x1 for w in value_words),
                    max(w.y1 for w in value_words),
                ],
                "confidence": str(max(Decimal(0), conf).quantize(Decimal("0.01"), ROUND_HALF_UP)),
            }
        else:
            result[name] = {"value": None, "bbox": None, "confidence": "0"}
    return {"fields": result}


@dataclass
class TesseractBackend:
    timeout_s: int
    runner: Runner = subprocess_runner
    name: str = "tesseract"
    _version: Optional[str] = field(default=None, repr=False)

    def version(self) -> str:
        if self._version is None:
            out = self.runner(["tesseract", "--version"], b"", self.timeout_s)
            self._version = out.splitlines()[0].strip() if out else "tesseract unknown"
        return self._version

    def run_config(self) -> dict:
        return {"timeout_s": self.timeout_s, "backend_version": self.version()}

    def extract(self, request: PageRequest) -> RawPageResult:
        version = self.version()
        base = dict(backend=self.name, model=version, model_digest=version, bbox_units="pixels")
        start = time.perf_counter()
        try:
            tsv = self.runner(
                ["tesseract", "stdin", "stdout", "--psm", "11", "tsv"],
                request.image_png,
                self.timeout_s,
            )
        except (BackendTimeout, BackendError) as e:
            return RawPageResult(text="", seconds=_seconds(start), error=str(e), **base)
        text = json.dumps(rules_extract(parse_tsv(tsv), request.fields))
        return RawPageResult(text=text, seconds=_seconds(start), **base)


# ---------------------------------------------------------------- fake (unit tests)


@dataclass
class FakeBackend:
    responses: Callable[[PageRequest], str]
    name: str = "fake"
    model: str = "fake-model"
    error: Optional[str] = None
    bbox_units: Optional[str] = None
    requests: list[PageRequest] = field(default_factory=list)

    def run_config(self) -> dict:
        return {"model": self.model}

    def extract(self, request: PageRequest) -> RawPageResult:
        self.requests.append(request)
        return RawPageResult(
            text="" if self.error else self.responses(request),
            backend=self.name,
            model=self.model,
            model_digest="fake-digest",
            seconds="0.000",
            error=self.error,
            bbox_units=self.bbox_units,
        )


# ---------------------------------------------------------------- selection


def get_backend(
    env: Mapping[str, str],
    transport: Transport = http_transport,
    runner: Runner = subprocess_runner,
) -> Backend:
    name = _required(env, "EXTRACT_BACKEND")
    if name not in BACKENDS:
        raise SettingsError(f"EXTRACT_BACKEND must be one of {BACKENDS}, got {name!r}")
    timeout_s = _positive_int(env, "EXTRACT_TIMEOUT_S")
    if name == "ollama":
        return OllamaBackend(
            url=_required(env, "OLLAMA_URL").rstrip("/"),
            model=_required(env, "OLLAMA_MODEL"),
            timeout_s=timeout_s,
            seed=_positive_int(env, "EXTRACT_SEED"),
            num_ctx=_positive_int(env, "OLLAMA_NUM_CTX"),
            prefill_empty_think=_flag(env, "OLLAMA_PREFILL_EMPTY_THINK"),
            transport=transport,
        )
    if name == "tesseract":
        return TesseractBackend(timeout_s=timeout_s, runner=runner)
    if name == "anthropic":
        if env.get("ANTHROPIC_ENABLED") != "1":
            raise SettingsError("the anthropic backend is off; set ANTHROPIC_ENABLED=1 to use it")
        return AnthropicBackend(
            api_key=_required(env, "ANTHROPIC_API_KEY"),
            model=_required(env, "ANTHROPIC_MODEL"),
            timeout_s=timeout_s,
            transport=transport,
        )
    raise SettingsError("the fake backend is for unit tests; construct FakeBackend directly")
