"""The LLM gateway (NFR-REL-05, NFR-PRV-12, NFR-PRV-15, NFR-MOD-08, NFR-TST-02).

Most tests use a scripted client and a clock that does not wait. The last group runs the real HTTP
client against a small server on this machine, so the translation of provider errors is tested without
calling a real provider.
"""

import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pydantic import BaseModel, SecretStr

from app.ai.llm import fake, prompts
from app.ai.llm.gateway import LLMGateway, build_client, build_gateway
from app.ai.llm.http_client import ChatCompletionsClient
from app.ai.llm.types import (
    LLMReply,
    ModelUnavailable,
    ProviderRejected,
    RequestRejected,
    Task,
    TemporaryError,
    ToolCall,
)
from app.config import LLMConfig, Settings, load_settings
from app.platform.audit.models import AuditLog

PRIMARY, FALLBACK = "qwen/qwen3.8-27b", "openai/gpt-oss-120b"
QUESTION = [{"role": "system", "content": "Answer."}, {"role": "user", "content": "Hello"}]
TOOLS = [{"type": "function", "function": {"name": "my_leave", "parameters": {"type": "object", "properties": {}}}}]


class Clock:
    """Time that only passes when something waits."""

    def __init__(self):
        self.now, self.waits = 1000.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


class ScriptedClient:
    """Answers with the given steps per model: a reply, an error, or a function that returns one."""

    name = "groq"

    def __init__(self, **steps):
        self.steps = {PRIMARY: list(steps.get("primary", [])), FALLBACK: list(steps.get("fallback", []))}
        self.calls = []

    def chat(self, messages, tools=None, response_format=None, *, task, model, max_tokens, timeout):
        self.calls.append({"model": model, "messages": messages, "tools": tools, "timeout": timeout,
                           "response_format": response_format})
        step = self.steps[model].pop(0)
        step = step() if callable(step) else step
        if isinstance(step, Exception):
            raise step
        step.model = model
        return step

    @property
    def models(self):
        return [c["model"] for c in self.calls]


@pytest.fixture
def rules(monkeypatch):
    """The offline rule of the copilot task answers "offline answer"."""
    monkeypatch.setitem(fake.RULES, Task.COPILOT, lambda messages, tools, fmt: LLMReply(text="offline answer"))


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def gateway(clock, rules):
    def _make(client, **config):
        return LLMGateway(LLMConfig(**config), client, sleep=clock.sleep, clock=clock)
    return _make


@pytest.fixture
def user(make_user):
    return make_user("ayse@company.com", "employee")


def entries(db):
    """The audited LLM calls as dicts, oldest first."""
    db.flush()
    rows = db.query(AuditLog).filter_by(action="llm.call").order_by(AuditLog.id).all()
    return [dict(part.split("=", 1) for part in r.details.split()) for r in rows]


# ---------- Primary → fallback → offline (NFR-REL-05) ----------

def test_nfr_rel_05_primary_model_answers(db, user, gateway):
    client = ScriptedClient(primary=[LLMReply(text="Hi", prompt_tokens=20, completion_tokens=3)])
    reply = gateway(client).complete(db, user, Task.COPILOT, QUESTION, prompt_id="copilot.v1")
    assert reply.text == "Hi" and not reply.offline and client.models == [PRIMARY]
    (entry,) = entries(db)
    assert entry["outcome"] == "ok" and entry["provider"] == "groq" and entry["prompt"] == "copilot.v1"
    assert (entry["tokens_in"], entry["tokens_out"]) == ("20", "3")


def test_nfr_rel_05_temporary_errors_are_retried_with_exponential_backoff(db, user, gateway, clock):
    client = ScriptedClient(primary=[TemporaryError("http_503"), TemporaryError("timeout"), LLMReply(text="Hi")])
    assert gateway(client).complete(db, user, Task.COPILOT, QUESTION).text == "Hi"
    assert client.models == [PRIMARY] * 3 and len(clock.waits) == 2
    assert 0.8 <= clock.waits[0] <= 1.2 and 1.6 <= clock.waits[1] <= 2.4
    assert entries(db)[0]["attempts"] == "3"


def test_nfr_rel_05_rate_limit_waits_as_long_as_the_provider_asks(db, user, gateway, clock):
    client = ScriptedClient(primary=[TemporaryError("rate_limited", retry_after=4), LLMReply(text="Hi")])
    assert gateway(client).complete(db, user, Task.COPILOT, QUESTION).text == "Hi"
    assert clock.waits == [4]


def test_nfr_rel_05_long_rate_limit_goes_to_the_fallback_model_without_waiting(db, user, gateway, clock):
    client = ScriptedClient(primary=[TemporaryError("rate_limited", retry_after=120)], fallback=[LLMReply(text="Hi")] * 2)
    gw = gateway(client)
    assert gw.complete(db, user, Task.COPILOT, QUESTION).model == FALLBACK
    assert clock.waits == []
    clock.now += 60  # longer than the cooldown, but the provider asked for two minutes
    gw.complete(db, user, Task.COPILOT, QUESTION)
    assert client.models == [PRIMARY, FALLBACK, FALLBACK]


def test_nfr_rel_05_decommissioned_model_is_replaced_by_the_fallback_model(db, user, gateway, clock):
    client = ScriptedClient(primary=[ModelUnavailable("model_unavailable")], fallback=[LLMReply(text="Hi")] * 2)
    gw = gateway(client)
    reply = gw.complete(db, user, Task.COPILOT, QUESTION)
    assert reply.text == "Hi" and reply.model == FALLBACK and not reply.offline
    assert [(e["model"], e["outcome"]) for e in entries(db)] == [(PRIMARY, "model_unavailable"), (FALLBACK, "ok")]
    # The next question goes straight to the fallback model.
    gw.complete(db, user, Task.COPILOT, QUESTION)
    assert client.models == [PRIMARY, FALLBACK, FALLBACK] and gw.status().model == FALLBACK


def test_nfr_rel_05_both_models_failing_ends_in_offline_mode(db, user, gateway, clock):
    client = ScriptedClient(primary=[TemporaryError("timeout")] * 3 + [LLMReply(text="Back")],
                            fallback=[TemporaryError("rate_limited")] * 3)
    gw = gateway(client)
    reply = gw.complete(db, user, Task.COPILOT, QUESTION)
    assert reply.text == "offline answer" and reply.offline
    assert [(e["provider"], e["outcome"]) for e in entries(db)] == [
        ("groq", "timeout"), ("groq", "rate_limited"), ("fake", "offline")]
    # While the models rest nobody waits for them; afterwards the primary model is tried again.
    assert gw.status().offline
    assert gw.complete(db, user, Task.COPILOT, QUESTION).offline and len(client.calls) == 6
    clock.now += 31
    assert gw.complete(db, user, Task.COPILOT, QUESTION).text == "Back" and not gw.status().offline


def test_nfr_rel_05_slow_primary_model_leaves_time_for_the_fallback(db, user, gateway, clock):
    def slow():
        clock.now += client.calls[-1]["timeout"]
        return TemporaryError("timeout")

    client = ScriptedClient(primary=[slow] * 3, fallback=[slow] * 3)
    started = clock.now
    assert gateway(client, timeout_seconds=12, total_seconds=30).complete(db, user, Task.COPILOT, QUESTION).offline
    assert FALLBACK in client.models
    assert clock.now - started <= 30.5


def test_nfr_rel_05_a_rejected_key_goes_offline_at_once(db, user, gateway):
    client = ScriptedClient(primary=[ProviderRejected("http_401")])
    assert gateway(client).complete(db, user, Task.COPILOT, QUESTION).offline
    assert client.models == [PRIMARY]


def test_nfr_rel_05_a_rejected_request_tries_the_fallback_but_does_not_rest_the_model(db, user, gateway):
    client = ScriptedClient(primary=[RequestRejected("http_400"), LLMReply(text="Hi")], fallback=[LLMReply(text="Yes")])
    gw = gateway(client)
    assert gw.complete(db, user, Task.COPILOT, QUESTION).text == "Yes"
    assert gw.complete(db, user, Task.COPILOT, QUESTION).text == "Hi"


def test_nfr_rel_05_unexpected_client_errors_do_not_break_the_feature(db, user, gateway):
    client = ScriptedClient(primary=[KeyError("x")] * 3, fallback=[LLMReply(text="Hi")])
    assert gateway(client).complete(db, user, Task.COPILOT, QUESTION).text == "Hi"
    assert entries(db)[0]["outcome"] == "error_KeyError"


# ---------- Answers the caller cannot use ----------

def test_nfr_sec_06_a_tool_that_was_not_offered_never_reaches_the_caller(db, user, gateway):
    bad = LLMReply(tool_calls=[ToolCall("terminate_employee", {"name": "Ayşe"})])
    client = ScriptedClient(primary=[bad] * 3, fallback=[LLMReply(tool_calls=[ToolCall("my_leave", {})])])
    reply = gateway(client).complete(db, user, Task.COPILOT, QUESTION, tools=TOOLS)
    assert [c.name for c in reply.tool_calls] == ["my_leave"]
    assert entries(db)[0]["outcome"] == "invalid_output"


class Sentiment(BaseModel):
    score: int
    comment: str


def test_nfr_rel_05_json_answers_are_validated_against_the_schema(db, user, gateway):
    client = ScriptedClient(primary=[LLMReply(text="not json"), LLMReply(text='{"score": "high"}'),
                                     LLMReply(text='{"score": 4, "comment": "write to [EMAIL_1]"}')])
    messages = [{"role": "user", "content": "Mail me at a@x.com"}]
    reply = gateway(client).complete(db, user, Task.COPILOT, messages, schema=Sentiment)
    assert reply.parsed == Sentiment(score=4, comment="write to a@x.com")
    assert client.calls[0]["response_format"] == {"type": "json_object"}
    with pytest.raises(ValueError):
        gateway(client).complete(db, user, Task.COPILOT, messages, schema=Sentiment, tools=TOOLS)


# ---------- What leaves the system (NFR-PRV-12, NFR-PRV-15) ----------

def test_nfr_prv_12_every_message_is_redacted_and_the_answer_restored(db, user, gateway):
    client = ScriptedClient(primary=[LLMReply(text="I will use [PHONE_1].",
                                              tool_calls=[ToolCall("my_leave", {"phone": "[PHONE_1]"})])])
    messages = [{"role": "system", "content": "Contact: hr@company.com"},
                {"role": "user", "content": "My phone is +90 532 123 45 67, my ID 12345678901"}]
    reply = gateway(client).complete(db, user, Task.COPILOT, messages, tools=TOOLS)
    sent = json.dumps(client.calls[0]["messages"])
    assert "532" not in sent and "12345678901" not in sent and "hr@company.com" not in sent
    assert reply.text == "I will use +90 532 123 45 67."
    assert reply.tool_calls[0].arguments == {"phone": "+90 532 123 45 67"}


def test_nfr_prv_12_tool_results_cannot_be_sent_to_a_model(db, user, gateway):
    client = ScriptedClient()
    for message in ({"role": "tool", "content": "balance: 9"}, {"role": "assistant", "content": "", "tool_calls": "x"}):
        with pytest.raises(ValueError):
            gateway(client).complete(db, user, Task.COPILOT, [message])
    assert client.calls == []


def test_nfr_prv_15_audit_has_metadata_but_no_content(db, user, gateway):
    client = ScriptedClient(primary=[LLMReply(text="secretanswer")])
    gateway(client).complete(db, user, Task.COPILOT, [{"role": "user", "content": "secretquestion"}])
    db.flush()
    row = db.query(AuditLog).filter_by(action="llm.call").one()
    assert row.actor_id == user.id and "secret" not in row.details
    assert {"task", "prompt", "provider", "model", "outcome", "attempts", "latency_ms", "tokens_in",
            "tokens_out"} == {part.split("=")[0] for part in row.details.split()}


def test_nfr_prv_15_payloads_are_printed_only_on_request_and_redacted(db, user, gateway, caplog):
    messages = [{"role": "user", "content": "I am a@x.com"}]
    with caplog.at_level(logging.INFO, logger="app.ai.llm.payload"):
        gateway(ScriptedClient(primary=[LLMReply(text="Hi")])).complete(db, user, Task.COPILOT, messages)
        assert "I am" not in caplog.text
        gateway(ScriptedClient(primary=[LLMReply(text="Hi")]), log_payloads=True).complete(
            db, user, Task.COPILOT, messages)
    assert "I am [EMAIL_1]" in caplog.text and "a@x.com" not in caplog.text


# ---------- Configuration (NFR-MOD-08, NFR-TST-02) ----------

def test_nfr_mod_08_provider_and_models_are_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    defaults = load_settings(tmp_path / "missing.yaml").ai.llm
    assert defaults.provider == "groq" and defaults.fallback_model == FALLBACK
    assert {defaults.tasks.of(t).model for t in Task} == {PRIMARY}
    client = build_client(defaults)
    assert client.name == "groq" and client.base_url == "https://api.groq.com/openai/v1"
    assert "gsk-test" not in repr(defaults)

    config = tmp_path / "config.yaml"
    config.write_text("ai:\n  llm:\n    provider: local\n    local_base_url: http://gpu-server:8000/v1\n"
                      "    fallback_model: null\n    tasks:\n      copilot: {model: my-qwen}\n", encoding="utf-8")
    local = load_settings(config).ai.llm
    client = build_client(local)
    assert client.name == "local" and client.base_url == "http://gpu-server:8000/v1"
    assert local.tasks.of(Task.COPILOT).model == "my-qwen" and local.tasks.of(Task.SENTIMENT).model == PRIMARY


def test_nfr_mod_08_the_api_key_is_refused_in_the_config_file(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("ai:\n  llm:\n    api_key: gsk-secret\n", encoding="utf-8")
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        load_settings(config)


def test_nfr_rel_05_without_an_api_key_the_system_starts_in_offline_mode(tmp_path, monkeypatch, db, user, rules):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    gw = build_gateway(load_settings(tmp_path / "missing.yaml"))
    assert gw.status().offline
    reply = gw.complete(db, user, Task.COPILOT, QUESTION)
    assert reply.offline and reply.text == "offline answer"
    assert [e["provider"] for e in entries(db)] == ["fake"]


def test_nfr_tst_02_tests_never_use_a_real_provider(app, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-real")
    assert isinstance(app.state.llm.client, fake.FakeClient)
    # Settings built in code never read the key, even when the developer has one.
    assert isinstance(build_client(Settings().ai.llm), fake.FakeClient)


def test_nfr_mod_08_prompts_are_versioned_files(tmp_path, monkeypatch):
    (tmp_path / "hello.v2.md").write_text("Today is $today.\n", encoding="utf-8")
    monkeypatch.setattr(prompts, "FOLDER", tmp_path)
    prompt = prompts.load("hello", 2, today="Monday")
    assert prompt.id == "hello.v2" and prompt.text == "Today is Monday."
    with pytest.raises(KeyError):
        prompts.load("hello", 2)


# ---------- The chat-completions client against a local HTTP server ----------

@pytest.fixture
def server():
    """A chat-completions server on this machine: ``server.answers`` maps a model to (status, body, headers)."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            httpd.requests.append(body)
            httpd.seen.append((self.path, self.headers.get("Authorization")))
            status, answer, headers = httpd.answers[body["model"]]
            if status == "slow":
                time.sleep(1)
                status = 200
            data = json.dumps(answer).encode()
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass  # the client gave up (timeout)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.answers, httpd.requests, httpd.seen = {}, [], []
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def completion(content="Hi", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"id": "1", "object": "chat.completion", "created": 1, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 2, "total_tokens": 13}}


def failure(status, code, **headers):
    return status, {"error": {"message": "failed", "type": "error", "code": code}}, headers


def http_client(server):
    return ChatCompletionsClient("groq", f"http://127.0.0.1:{server.server_port}/openai/v1", "gsk-test",
                                  {PRIMARY: "none", FALLBACK: "low"})


def ask(server, timeout=10.0, **options):
    return http_client(server).chat(QUESTION, task=Task.COPILOT, model=PRIMARY, max_tokens=100, timeout=timeout,
                                    **options)


def test_nfr_mod_08_http_client_sends_the_settings_and_reads_tool_calls(server):
    call = {"id": "c1", "type": "function", "function": {"name": "my_leave", "arguments": '{"year": 2026}'}}
    server.answers[PRIMARY] = (200, completion("<think>hm</think>Sure", [call]), {})
    reply = ask(server, tools=TOOLS)
    assert reply.text == "Sure" and reply.tool_calls == [ToolCall("my_leave", {"year": 2026})]
    assert (reply.prompt_tokens, reply.completion_tokens) == (11, 2)
    assert server.seen == [("/openai/v1/chat/completions", "Bearer gsk-test")]
    sent = server.requests[0]
    assert sent["reasoning_effort"] == "none" and sent["max_tokens"] == 100 and sent["tools"] == TOOLS


@pytest.mark.parametrize("answer, error, outcome", [
    (failure(404, "model_not_found"), ModelUnavailable, "model_unavailable"),
    (failure(400, "model_decommissioned"), ModelUnavailable, "model_unavailable"),
    (failure(429, "rate_limit_exceeded", **{"Retry-After": "7"}), TemporaryError, "rate_limited"),
    (failure(503, "unavailable"), TemporaryError, "http_503"),
    (failure(400, "tool_use_failed"), TemporaryError, "invalid_output"),
    (failure(400, "invalid_request"), RequestRejected, "http_400"),
    (failure(401, "invalid_api_key"), ProviderRejected, "http_401"),
])
def test_nfr_rel_05_provider_errors_are_recognised(server, answer, error, outcome):
    server.answers[PRIMARY] = answer
    with pytest.raises(error) as caught:
        ask(server)
    assert caught.value.outcome == outcome
    if outcome == "rate_limited":
        assert caught.value.retry_after == 7


@pytest.mark.parametrize("body, outcome", [
    ({"choices": []}, "invalid_response"),
    (["unexpected"], "invalid_response"),
    (completion("", [{"id": "c1", "type": "function", "function": {"name": "my_leave", "arguments": "{broken"}}]),
     "invalid_output"),
])
def test_nfr_rel_05_unusable_responses_count_as_temporary_errors(server, body, outcome):
    server.answers[PRIMARY] = (200, body, {})
    with pytest.raises(TemporaryError, match=outcome):
        ask(server)


def test_nfr_rel_05_timeouts_and_unreachable_servers_are_recognised(server):
    server.answers[PRIMARY] = ("slow", completion(), {})
    with pytest.raises(TemporaryError, match="timeout"):
        ask(server, timeout=0.2)
    client = ChatCompletionsClient("local", "http://127.0.0.1:9/v1")
    with pytest.raises(TemporaryError):
        client.chat(QUESTION, task=Task.COPILOT, model="m", max_tokens=10, timeout=3)


@pytest.mark.parametrize("primary, outcome", [
    (("slow", completion(), {}), "timeout"),
    (failure(429, "rate_limit_exceeded"), "rate_limited"),
    (failure(400, "model_decommissioned"), "model_unavailable"),
])
def test_nfr_rel_05_configured_provider_failing_goes_primary_fallback_offline(server, db, user, rules, primary, outcome):
    """With a key configured: the primary model fails, the fallback answers; then both fail and the rules answer."""
    config = LLMConfig(provider="groq", api_key=SecretStr("gsk-test"), timeout_seconds=0.3, max_retries=1,
                       groq_base_url=f"http://127.0.0.1:{server.server_port}/openai/v1", backoff_seconds=0.01,
                       cooldown_seconds=0, model_gone_seconds=0)
    gw = LLMGateway(config, build_client(config))
    server.answers = {PRIMARY: primary, FALLBACK: (200, completion("From the fallback"), {})}
    reply = gw.complete(db, user, Task.COPILOT, QUESTION)
    assert reply.text == "From the fallback" and not reply.offline

    server.answers[FALLBACK] = failure(503, "unavailable")
    reply = gw.complete(db, user, Task.COPILOT, QUESTION)
    assert reply.text == "offline answer" and reply.offline
    assert [e["outcome"] for e in entries(db)] == [outcome, "ok", outcome, "http_503", "offline"]
