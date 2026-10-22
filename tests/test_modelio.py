"""The one model interface: backend selection, request shapes, no retries, Tesseract rules."""

import io
import json
import socket
import urllib.error
import urllib.request

import pytest

from freight_exceptions.modelio import (
    CAUTIOUS_CHARS_PER_TOKEN,
    NAV_OUTPUT_RESERVE,
    AnthropicBackend,
    BackendError,
    BackendTimeout,
    BackendUnavailable,
    EmbedRequest,
    FakeBackend,
    NavRequest,
    OllamaBackend,
    PageRequest,
    TesseractBackend,
    get_backend,
    get_embed_backend,
    get_nav_backend,
    http_transport,
    parse_tsv,
    rules_extract,
)
from freight_exceptions.settings import SettingsError

OLLAMA_ENV = {
    "EXTRACT_BACKEND": "ollama",
    "EXTRACT_TIMEOUT_S": "30",
    "EXTRACT_SEED": "42",
    "OLLAMA_URL": "http://127.0.0.1:11434/",
    "OLLAMA_MODEL": "some-vlm:4b",
    "OLLAMA_NUM_CTX": "4096",
    "OLLAMA_PREFILL_EMPTY_THINK": "0",
}
TAGS = json.dumps({"models": [{"name": "some-vlm:4b", "digest": "abc123"}]}).encode()
REQ = PageRequest(
    image_png=b"\x89PNG fake",
    doc_type="packing_list",
    fields=("quantity",),
    prompt_text="read the page",
    prompt_version="extract_page/v1",
    json_schema={"type": "object"},
)


class FakeTransport:
    def __init__(self, chat=None, exc=None):
        self.calls = []
        self.chat = chat
        self.exc = exc

    def __call__(self, method, url, body, headers, timeout):
        self.calls.append((method, url, body, dict(headers), timeout))
        if url.endswith("/api/tags"):
            return TAGS
        if url.endswith("/api/version"):
            return json.dumps({"version": "0.99.9"}).encode()
        if self.exc:
            raise self.exc
        return json.dumps(self.chat).encode()


def test_backend_is_chosen_by_env():
    backend = get_backend(OLLAMA_ENV, transport=FakeTransport())
    assert isinstance(backend, OllamaBackend)
    assert backend.url == "http://127.0.0.1:11434"
    assert isinstance(get_backend({**OLLAMA_ENV, "EXTRACT_BACKEND": "tesseract"}), TesseractBackend)


@pytest.mark.parametrize("value", ["", "openai", "fake"])
def test_unknown_missing_or_fake_backend_is_refused(value):
    with pytest.raises(SettingsError):
        get_backend({**OLLAMA_ENV, "EXTRACT_BACKEND": value})


@pytest.mark.parametrize(
    "missing", ["OLLAMA_URL", "OLLAMA_MODEL", "EXTRACT_TIMEOUT_S", "EXTRACT_SEED"]
)
def test_missing_ollama_setting_is_an_error(missing):
    env = {k: v for k, v in OLLAMA_ENV.items() if k != missing}
    with pytest.raises(SettingsError, match=missing):
        get_backend(env)


def test_bad_timeout_is_an_error():
    with pytest.raises(SettingsError):
        get_backend({**OLLAMA_ENV, "EXTRACT_TIMEOUT_S": "0"})


def test_ollama_payload_disables_thinking_and_pins_sampling():
    t = FakeTransport(
        chat={"message": {"content": "{}"}, "prompt_eval_count": 900, "eval_count": 80}
    )
    backend = get_backend(OLLAMA_ENV, transport=t)
    result = backend.extract(REQ)
    method, url, body, headers, timeout = t.calls[-1]
    payload = json.loads(body)
    assert (method, url, timeout) == ("POST", "http://127.0.0.1:11434/api/chat", 30)
    assert payload["think"] is False
    assert payload["stream"] is False
    assert payload["format"] == {"type": "object"}
    assert payload["options"] == {
        "temperature": 0,
        "seed": 42,
        "num_ctx": 4096,
        "num_predict": 2048,
    }
    assert [m["role"] for m in payload["messages"]] == ["user"]
    assert payload["model"] == "some-vlm:4b"
    assert payload["messages"][0]["images"] and payload["messages"][0]["content"] == "read the page"
    assert (result.backend, result.model, result.model_digest) == (
        "ollama",
        "some-vlm:4b",
        "abc123",
    )
    assert (result.tokens_in, result.tokens_out, result.error) == (900, 80, None)
    assert not result.thinking_leaked


def test_ollama_can_prefill_an_empty_think_block():
    t = FakeTransport(chat={"message": {"content": "{}"}})
    env = {**OLLAMA_ENV, "OLLAMA_PREFILL_EMPTY_THINK": "1"}
    get_backend(env, transport=t).extract(REQ)
    messages = json.loads(t.calls[-1][2])["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["content"].startswith("<think>") and "</think>" in messages[1]["content"]


@pytest.mark.parametrize("value", ["", "yes", "2"])
def test_prefill_flag_must_be_0_or_1(value):
    with pytest.raises(SettingsError, match="OLLAMA_PREFILL_EMPTY_THINK"):
        get_backend({**OLLAMA_ENV, "OLLAMA_PREFILL_EMPTY_THINK": value})


def test_ollama_cut_output_is_an_error():
    t = FakeTransport(chat={"message": {"content": "", "thinking": "..."}, "done_reason": "length"})
    result = get_backend(OLLAMA_ENV, transport=t).extract(REQ)
    assert result.error.startswith("output cut")
    assert result.thinking_leaked


def test_ollama_records_leaked_thinking():
    t = FakeTransport(chat={"message": {"content": "{}", "thinking": "hmm"}})
    assert get_backend(OLLAMA_ENV, transport=t).extract(REQ).thinking_leaked


def test_ollama_timeout_is_returned_and_not_retried():
    t = FakeTransport(exc=BackendTimeout("timed out after 30s"))
    result = get_backend(OLLAMA_ENV, transport=t).extract(REQ)
    assert result.error == "timed out after 30s"
    assert sum(1 for c in t.calls if c[1].endswith("/api/chat")) == 1


def refusing(*args, **kwargs):
    raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))


def http_error(code):
    def raiser(*args, **kwargs):
        raise urllib.error.HTTPError("http://x", code, "msg", {}, io.BytesIO(b"body"))

    return raiser


def test_http_transport_separates_unavailable_from_page_errors(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", refusing)
    with pytest.raises(BackendUnavailable, match="connection failed"):
        http_transport("POST", "http://x", b"", {}, 1)
    monkeypatch.setattr(urllib.request, "urlopen", http_error(503))
    with pytest.raises(BackendUnavailable, match="HTTP 503"):
        http_transport("POST", "http://x", b"", {}, 1)
    monkeypatch.setattr(urllib.request, "urlopen", http_error(400))
    with pytest.raises(BackendError, match="HTTP 400") as e:
        http_transport("POST", "http://x", b"", {}, 1)
    assert not isinstance(e.value, BackendUnavailable)
    timeout = urllib.error.URLError(socket.timeout("timed out"))
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(timeout))
    with pytest.raises(BackendTimeout):
        http_transport("POST", "http://x", b"", {}, 1)


def test_unavailable_backend_raises_instead_of_returning_a_page_error():
    t = FakeTransport(exc=BackendUnavailable("connection failed: refused"))
    with pytest.raises(BackendUnavailable):
        get_backend(OLLAMA_ENV, transport=t).extract(REQ)
    assert sum(1 for c in t.calls if c[1].endswith("/api/chat")) == 1
    a = FakeTransport(exc=BackendUnavailable("HTTP 503"))
    with pytest.raises(BackendUnavailable):
        get_backend({**ANTHROPIC_ENV, "ANTHROPIC_ENABLED": "1"}, transport=a).extract(REQ)


def test_ollama_run_config_records_every_output_setting():
    backend = get_backend(OLLAMA_ENV, transport=FakeTransport())
    assert backend.run_config() == {
        "model": "some-vlm:4b",
        "num_ctx": 4096,
        "prefill_empty_think": False,
        "seed": 42,
        "timeout_s": 30,
        "backend_version": "0.99.9",
    }
    changed = get_backend({**OLLAMA_ENV, "OLLAMA_NUM_CTX": "8192"}, transport=FakeTransport())
    assert changed.run_config() != backend.run_config()


def test_other_backends_run_config():
    anthropic = get_backend({**ANTHROPIC_ENV, "ANTHROPIC_ENABLED": "1"}, transport=FakeTransport())
    assert anthropic.run_config() == {
        "model": "some-claude-model",
        "timeout_s": 30,
        "backend_version": "2023-06-01",
    }
    runner = lambda args, stdin, timeout: "tesseract 5.3.4\n leptonica"  # noqa: E731
    tess = get_backend({"EXTRACT_BACKEND": "tesseract", "EXTRACT_TIMEOUT_S": "10"}, runner=runner)
    assert tess.run_config() == {"timeout_s": 10, "backend_version": "tesseract 5.3.4"}


def test_ollama_missing_model_is_an_error():
    t = FakeTransport()
    backend = get_backend({**OLLAMA_ENV, "OLLAMA_MODEL": "not-pulled"}, transport=t)
    with pytest.raises(Exception, match="not pulled"):
        backend.extract(REQ)


ANTHROPIC_ENV = {
    "EXTRACT_BACKEND": "anthropic",
    "EXTRACT_TIMEOUT_S": "30",
    "ANTHROPIC_API_KEY": "test-key",
    "ANTHROPIC_MODEL": "some-claude-model",
}


def test_anthropic_is_off_by_default():
    with pytest.raises(SettingsError, match="ANTHROPIC_ENABLED"):
        get_backend(ANTHROPIC_ENV)
    with pytest.raises(SettingsError, match="ANTHROPIC_ENABLED"):
        get_backend({**ANTHROPIC_ENV, "ANTHROPIC_ENABLED": "0"})


def test_anthropic_request_and_response_with_fake_transport():
    t = FakeTransport(
        chat={
            "model": "some-claude-model-2026",
            "content": [{"type": "text", "text": '{"fields": {}}'}],
            "usage": {"input_tokens": 1500, "output_tokens": 60},
        }
    )
    backend = get_backend({**ANTHROPIC_ENV, "ANTHROPIC_ENABLED": "1"}, transport=t)
    assert isinstance(backend, AnthropicBackend)
    assert "test-key" not in repr(backend)
    result = backend.extract(REQ)
    method, url, body, headers, _ = t.calls[-1]
    payload = json.loads(body)
    assert method == "POST" and url.endswith("/v1/messages")
    assert headers["x-api-key"] == "test-key"
    assert payload["temperature"] == 0 and payload["model"] == "some-claude-model"
    assert [c["type"] for c in payload["messages"][0]["content"]] == ["image", "text"]
    assert result.text == '{"fields": {}}'
    assert (result.model_digest, result.tokens_in, result.tokens_out) == (
        "some-claude-model-2026",
        1500,
        60,
    )


def test_anthropic_error_is_returned_and_not_retried():
    t = FakeTransport(exc=BackendTimeout("timed out after 30s"))
    backend = get_backend({**ANTHROPIC_ENV, "ANTHROPIC_ENABLED": "1"}, transport=t)
    assert backend.extract(REQ).error == "timed out after 30s"
    assert len(t.calls) == 1


# ---------------------------------------------------------------- Tesseract rules

HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)


def tsv(words):
    rows = [HEADER]
    for i, (text, x, y, w, h) in enumerate(words):
        rows.append(f"5\t1\t{i + 1}\t1\t1\t1\t{x}\t{y}\t{w}\t{h}\t90.5\t{text}")
    return "\n".join(rows)


def test_rules_value_right_of_label_layout_a():
    words = parse_tsv(
        tsv(
            [
                ("Gross", 90, 240, 60, 20),
                ("Weight", 155, 240, 70, 20),
                ("(kg)", 230, 240, 40, 20),
                ("2479", 430, 241, 60, 20),
                ("Consignee", 90, 320, 110, 20),
                ("Example", 430, 320, 90, 20),
                ("Importer", 525, 320, 90, 20),
                ("LLC", 620, 320, 40, 20),
            ]
        )
    )
    out = rules_extract(words, ("gross_weight_kg", "consignee", "quantity"))["fields"]
    assert out["gross_weight_kg"] == {
        "value": "2479",
        "bbox": [430, 241, 490, 261],
        "confidence": "0.91",
    }
    assert out["consignee"]["value"] == "Example Importer LLC"
    assert out["quantity"] == {"value": None, "bbox": None, "confidence": "0"}


def test_rules_value_below_label_two_columns_layout_b():
    words = parse_tsv(
        tsv(
            [
                ("Quantity", 96, 244, 90, 20),
                ("Container", 656, 244, 100, 20),
                ("No.", 760, 244, 40, 20),
                ("48", 96, 286, 30, 20),
                ("ZXSU6289844", 656, 286, 170, 20),
            ]
        )
    )
    out = rules_extract(words, ("quantity", "container_no"))["fields"]
    assert out["quantity"]["value"] == "48"
    assert out["container_no"]["value"] == "ZXSU6289844"


def test_rules_value_below_label_layout_c():
    words = parse_tsv(
        tsv(
            [
                ("HTS", 90, 240, 50, 20),
                ("Code", 145, 240, 60, 20),
                ("8471.50.0150", 90, 278, 160, 20),
                ("Quantity", 90, 352, 90, 20),
                ("48", 90, 390, 30, 20),
            ]
        )
    )
    out = rules_extract(words, ("hts_code", "quantity"))["fields"]
    assert out["hts_code"]["value"] == "8471.50.0150"
    assert out["quantity"]["value"] == "48"


def test_tesseract_backend_reports_pixels_and_version():
    calls = []

    def runner(args, stdin, timeout):
        calls.append(args)
        if "--version" in args:
            return "tesseract 5.3.4\n leptonica"
        return tsv([("Quantity", 90, 240, 90, 20), ("48", 430, 240, 30, 20)])

    result = TesseractBackend(timeout_s=10, runner=runner).extract(REQ)
    assert result.bbox_units == "pixels"
    assert result.model == "tesseract 5.3.4"
    assert json.loads(result.text)["fields"]["quantity"]["value"] == "48"


def test_tesseract_timeout_is_returned_and_not_retried():
    calls = []

    def runner(args, stdin, timeout):
        calls.append(args)
        if "--version" in args:
            return "tesseract 5.3.4"
        raise BackendTimeout("timed out after 10s")

    result = TesseractBackend(timeout_s=10, runner=runner).extract(REQ)
    assert result.error == "timed out after 10s"
    assert len(calls) == 2


# ---------------------------------------------------------------- embeddings (M10.2, ADR-025)

EMBED_ENV = {
    "EMBED_BACKEND": "ollama",
    "EMBED_TIMEOUT_S": "30",
    "OLLAMA_URL": "http://127.0.0.1:11434/",
    "OLLAMA_EMBED_MODEL": "some-embedder:latest",
}
EMBED_TAGS = json.dumps({"models": [{"name": "some-embedder:latest", "digest": "e1e1"}]}).encode()


class EmbedTransport:
    def __init__(self, answer=None, exc=None):
        self.calls = []
        self.answer = answer if answer is not None else {"embeddings": [[0.6, 0.8]]}
        self.exc = exc

    def __call__(self, method, url, body, headers, timeout):
        self.calls.append((method, url, body, timeout))
        if url.endswith("/api/tags"):
            return EMBED_TAGS
        if url.endswith("/api/version"):
            return json.dumps({"version": "0.99.9"}).encode()
        if self.exc:
            raise self.exc
        return json.dumps(self.answer).encode()


def embed_backend(t):
    return get_embed_backend(EMBED_ENV, transport=t)


def test_embed_posts_one_text_without_truncation_and_records_the_model():
    t = EmbedTransport(answer={"embeddings": [[0.6, 0.8]], "prompt_eval_count": 7})
    res = embed_backend(t).embed(
        EmbedRequest(text="search_query: a keyboard", prompt_version="p/v1")
    )
    method, url, body, timeout = t.calls[-1]
    assert (method, url, timeout) == ("POST", "http://127.0.0.1:11434/api/embed", 30)
    assert json.loads(body) == {
        "model": "some-embedder:latest",
        "input": "search_query: a keyboard",
        "truncate": False,
    }
    assert res.vector == (0.6, 0.8) and res.dim == 2 and res.tokens_in == 7
    assert (res.backend, res.model, res.model_digest) == ("ollama", "some-embedder:latest", "e1e1")


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"embeddings": []},
        {"embeddings": [[0.1], [0.2]]},
        {"embeddings": [[]]},
        {"embeddings": [[0.1, "x"]]},
        {"embeddings": [[0.1, True]]},
        {"embeddings": [[0.1, None]]},
    ],
)
def test_embed_rejects_an_answer_that_is_not_one_numeric_vector(answer):
    with pytest.raises(BackendError):
        embed_backend(EmbedTransport(answer=answer)).embed(EmbedRequest("x", "p/v1"))


def test_embed_rejects_non_finite_values():
    def call(method, url, body, headers, timeout):
        if url.endswith("/api/tags"):
            return EMBED_TAGS
        return b'{"embeddings": [[0.1, NaN]]}'

    with pytest.raises(BackendError, match="finite"):
        embed_backend(call).embed(EmbedRequest("x", "p/v1"))


def test_embed_errors_propagate_and_are_not_retried():
    t = EmbedTransport(exc=BackendTimeout("timed out after 30s"))
    with pytest.raises(BackendTimeout):
        embed_backend(t).embed(EmbedRequest("x", "p/v1"))
    assert sum(url.endswith("/api/embed") for _, url, _, _ in t.calls) == 1
    with pytest.raises(BackendUnavailable):
        embed_backend(EmbedTransport(exc=BackendUnavailable("HTTP 503"))).embed(
            EmbedRequest("x", "p/v1")
        )


def test_embed_config_reports_model_and_backend_version():
    cfg = embed_backend(EmbedTransport()).embed_config()
    assert cfg == {
        "model": "some-embedder:latest",
        "timeout_s": 30,
        "truncate": False,
        "backend_version": "0.99.9",
    }


def test_embed_backend_selection_errors():
    with pytest.raises(SettingsError, match="EMBED_BACKEND"):
        get_embed_backend({**EMBED_ENV, "EMBED_BACKEND": "tesseract"})
    with pytest.raises(SettingsError, match="fake backend"):
        get_embed_backend({**EMBED_ENV, "EMBED_BACKEND": "fake"})
    missing = dict(EMBED_ENV)
    del missing["OLLAMA_EMBED_MODEL"]
    with pytest.raises(SettingsError, match="OLLAMA_EMBED_MODEL"):
        get_embed_backend(missing)


def test_fake_embedder_is_deterministic_and_records_requests():
    a, b = FakeBackend(), FakeBackend()
    ra = a.embed(EmbedRequest("search_query: x", "p/v1"))
    assert ra.vector == b.embed(EmbedRequest("search_query: x", "p/v1")).vector
    assert ra.vector != a.embed(EmbedRequest("search_query: y", "p/v1")).vector
    assert ra.dim == len(ra.vector) == 768 and ra.model_digest == "fake-digest"
    assert [r.text for r in a.embed_requests] == ["search_query: x", "search_query: y"]


# ---------------------------------------------------------------- navigation (R2, ADR-026)

NAV_ENV = {
    "NAV_BACKEND": "ollama",
    "NAV_TIMEOUT_S": "30",
    "NAV_SEED": "42",
    "OLLAMA_URL": "http://127.0.0.1:11434/",
    "OLLAMA_NAV_MODEL": "some-vlm:4b",
    "OLLAMA_NAV_NUM_CTX": "4096",
    "OLLAMA_NAV_PREFILL_EMPTY_THINK": "0",
}
NAV_REQ = NavRequest(prompt_text="pick one", prompt_version="tree_nav/v1", json_schema={"a": 1})


def test_nav_posts_text_only_with_schema_and_pinned_sampling():
    t = FakeTransport(
        chat={
            "message": {"content": '{"choices": []}'},
            "done_reason": "stop",
            "prompt_eval_count": 90,
            "eval_count": 7,
        }
    )
    backend = get_nav_backend(NAV_ENV, transport=t)
    result = backend.navigate(NAV_REQ)
    method, url, body, _, timeout = t.calls[-1]
    payload = json.loads(body)
    assert (method, url, timeout) == ("POST", "http://127.0.0.1:11434/api/chat", 30)
    assert payload["messages"] == [{"role": "user", "content": "pick one"}]
    assert (
        payload["format"] == {"a": 1} and payload["think"] is False and payload["stream"] is False
    )
    assert payload["options"]["temperature"] == 0 and payload["options"]["seed"] == 42
    assert payload["options"]["num_ctx"] == 4096
    assert payload["options"]["num_predict"] == NAV_OUTPUT_RESERVE
    assert (result.backend, result.model, result.model_digest) == (
        "ollama",
        "some-vlm:4b",
        "abc123",
    )
    assert (result.text, result.tokens_in, result.tokens_out) == ('{"choices": []}', 90, 7)
    assert result.error is None and float(result.seconds) >= 0


def test_nav_can_prefill_an_empty_think_block():
    t = FakeTransport(chat={"message": {"content": "{}"}})
    get_nav_backend({**NAV_ENV, "OLLAMA_NAV_PREFILL_EMPTY_THINK": "1"}, transport=t).navigate(
        NAV_REQ
    )
    assert json.loads(t.calls[-1][2])["messages"][-1]["role"] == "assistant"


def test_nav_prefill_flag_is_independent_of_the_extraction_flag():
    t = FakeTransport(chat={"message": {"content": "{}"}})
    env = {**NAV_ENV, "OLLAMA_PREFILL_EMPTY_THINK": "1"}  # the extraction flag
    get_nav_backend(env, transport=t).navigate(NAV_REQ)
    assert json.loads(t.calls[-1][2])["messages"][-1]["role"] == "user"
    missing = {k: v for k, v in NAV_ENV.items() if k != "OLLAMA_NAV_PREFILL_EMPTY_THINK"}
    with pytest.raises(SettingsError, match="OLLAMA_NAV_PREFILL_EMPTY_THINK"):
        get_nav_backend(missing)


def _chat_calls(t):
    return [c for c in t.calls if c[1].endswith("/api/chat")]


LIMIT = 4096 - NAV_OUTPUT_RESERVE


def _req(chars: int) -> NavRequest:
    return NavRequest(prompt_text="x" * chars, prompt_version="tree_nav/v2", json_schema={})


def test_nav_pre_call_guard_blocks_a_prompt_over_the_limit_without_a_model_call():
    t = FakeTransport(chat={"message": {"content": "{}"}})
    backend = get_nav_backend(NAV_ENV, transport=t)
    over = backend.navigate(_req(int(CAUTIOUS_CHARS_PER_TOKEN * LIMIT) + 1))
    assert over.error == f"prompt too long: est {LIMIT + 1} tokens > limit {LIMIT}"
    assert _chat_calls(t) == []
    assert (over.text, over.tokens_in, over.tokens_out) == ("", None, None)
    assert over.tokens_in_est == LIMIT + 1 and over.prompt_chars == 3 * LIMIT + 1


def test_nav_pre_call_guard_allows_exactly_the_limit():
    t = FakeTransport(chat={"message": {"content": "{}"}})
    ok = get_nav_backend(NAV_ENV, transport=t).navigate(_req(int(CAUTIOUS_CHARS_PER_TOKEN * LIMIT)))
    assert ok.error is None and ok.tokens_in_est == LIMIT
    assert len(_chat_calls(t)) == 1


def test_nav_post_call_guard_flags_a_full_context():
    def run(tokens_in, tokens_out):
        chat = {
            "message": {"content": "{}"},
            "done_reason": "stop",
            "prompt_eval_count": tokens_in,
            "eval_count": tokens_out,
        }
        return get_nav_backend(NAV_ENV, transport=FakeTransport(chat=chat)).navigate(NAV_REQ)

    assert run(4000, 95).error is None
    assert run(4000, 96).error == "context full: 4000 + 96 tokens >= num_ctx 4096"
    assert run(4096, 0).error.startswith("context full")


def test_nav_flags_a_token_count_that_is_too_small_for_the_prompt():
    def run(chars, tokens_in):
        chat = {"message": {"content": "{}"}, "prompt_eval_count": tokens_in, "eval_count": 5}
        t = FakeTransport(chat=chat)
        return get_nav_backend(NAV_ENV, transport=t).navigate(_req(chars))

    cached = run(6000, 40)  # a cached prefix: only the new tokens were counted
    assert cached.tokens_in_partial is True
    assert (cached.tokens_in, cached.tokens_in_est, cached.prompt_chars) == (40, 2000, 6000)
    assert run(6000, 1000).tokens_in_partial is False  # 1000 * 6 chars covers the prompt
    assert run(6000, 999).tokens_in_partial is True
    chat = {"message": {"content": "{}"}}  # no count at all: the None stays visible
    none = get_nav_backend(NAV_ENV, transport=FakeTransport(chat=chat)).navigate(NAV_REQ)
    assert none.tokens_in is None and none.tokens_in_partial is False


def test_nav_cut_output_and_timeout_are_errors_and_not_retried():
    cut = FakeTransport(chat={"message": {"content": '{"cho'}, "done_reason": "length"})
    assert "output cut" in get_nav_backend(NAV_ENV, transport=cut).navigate(NAV_REQ).error
    slow = FakeTransport(exc=BackendTimeout("timed out after 30s"))
    result = get_nav_backend(NAV_ENV, transport=slow).navigate(NAV_REQ)
    assert result.error == "timed out after 30s" and result.text == ""
    assert len([c for c in slow.calls if c[1].endswith("/api/chat")]) == 1


def test_nav_outage_raises_instead_of_returning_an_error():
    t = FakeTransport(exc=BackendUnavailable("connection failed"))
    with pytest.raises(BackendUnavailable):
        get_nav_backend(NAV_ENV, transport=t).navigate(NAV_REQ)


def test_nav_config_reports_every_output_setting():
    cfg = get_nav_backend(NAV_ENV, transport=FakeTransport()).nav_config()
    assert cfg == {
        "model": "some-vlm:4b",
        "num_ctx": 4096,
        "prefill_empty_think": False,
        "seed": 42,
        "timeout_s": 30,
        "backend_version": "0.99.9",
    }


def test_nav_backend_selection_errors():
    with pytest.raises(SettingsError, match="NAV_BACKEND"):
        get_nav_backend({**NAV_ENV, "NAV_BACKEND": "gpt"})
    with pytest.raises(SettingsError, match="unit tests"):
        get_nav_backend({**NAV_ENV, "NAV_BACKEND": "fake"})
    with pytest.raises(SettingsError, match="ANTHROPIC_ENABLED"):
        get_nav_backend({**NAV_ENV, "NAV_BACKEND": "anthropic"})
    for missing in ("NAV_BACKEND", "NAV_TIMEOUT_S", "NAV_SEED", "OLLAMA_NAV_MODEL"):
        with pytest.raises(SettingsError, match=missing):
            get_nav_backend({k: v for k, v in NAV_ENV.items() if k != missing})
    with pytest.raises(SettingsError, match="OLLAMA_NAV_MODEL"):
        get_nav_backend({**NAV_ENV, "OLLAMA_NAV_MODEL": ""})


def test_nav_anthropic_request_and_response_with_fake_transport():
    t = FakeTransport(
        chat={
            "model": "some-claude-model-2026",
            "content": [{"type": "text", "text": '{"choices": []}'}],
            "usage": {"input_tokens": 400, "output_tokens": 20},
        }
    )
    env = {
        "NAV_BACKEND": "anthropic",
        "NAV_TIMEOUT_S": "30",
        "ANTHROPIC_ENABLED": "1",
        "ANTHROPIC_API_KEY": "test-key",
        "ANTHROPIC_MODEL": "some-claude-model",
    }
    result = get_nav_backend(env, transport=t).navigate(NAV_REQ)
    payload = json.loads(t.calls[-1][2])
    assert payload["messages"] == [{"role": "user", "content": "pick one"}]
    assert payload["temperature"] == 0
    assert (result.text, result.tokens_in, result.tokens_out, result.error) == (
        '{"choices": []}',
        400,
        20,
        None,
    )


def test_fake_nav_backend_records_requests_and_can_fail():
    fake = FakeBackend(nav_fn=lambda r: '{"choices": []}')
    assert fake.navigate(NAV_REQ).text == '{"choices": []}' and fake.nav_requests == [NAV_REQ]
    failing = FakeBackend(nav_error="boom")
    assert failing.navigate(NAV_REQ).error == "boom"
