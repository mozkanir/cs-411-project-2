"""The only way from Module 4 to a language model (AD-26, NFR-REL-05, NFR-PRV-12, NFR-PRV-15).

``complete`` makes one logical call:

    redact → primary model (retries) → fallback model (retries) → offline rules → restore → audit

- **Privacy.** Every message is redacted here. Messages with the role ``tool`` are refused: results of
  tools (balances, salaries) are shown to the user by templates and never go back to a model (AD-28).
- **Reliability.** Timeouts, rate limits and server errors are retried with exponential backoff inside a
  time budget. A model that is gone or keeps failing is replaced by the fallback model and rested for a
  while, so the next users do not wait for it again. The last step, the rules, needs no network.
- **Safety.** A tool call the caller did not offer, or an answer that does not fit the requested schema,
  counts as a failed attempt and never reaches the caller.
- **Audit.** One entry per model tried, with metadata only: task, prompt version, provider, model,
  outcome, attempts, latency and tokens. Never the content.

Nothing is written to the database before the model has answered, so a slow model never holds a lock.
The audit entries join the caller's transaction, like every ``audit.record``.
"""

import json
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.ai.llm.fake import MODEL as RULES_MODEL
from app.ai.llm.fake import FakeClient
from app.ai.llm.http_client import ChatCompletionsClient
from app.ai.llm.redaction import Redactor
from app.ai.llm.types import (
    LLMClient,
    LLMError,
    LLMReply,
    Message,
    ModelUnavailable,
    ProviderRejected,
    Task,
    TemporaryError,
    ToolCall,
)
from app.config import LLMConfig, Settings
from app.platform.audit import service as audit

log = logging.getLogger(__name__)
payload_log = logging.getLogger("app.ai.llm.payload")

INVALID_OUTPUT = "invalid_output"


@dataclass
class _Tried:
    """What happened with one model; becomes one audit entry."""

    provider: str
    model: str
    outcome: str
    attempts: int
    seconds: float
    reply: LLMReply | None = None
    error: LLMError | None = None


@dataclass(frozen=True)
class GatewayStatus:
    provider: str
    model: str | None
    offline: bool  # no language model is configured, or every model is resting after failures


class LLMGateway:
    def __init__(self, config: LLMConfig, client: LLMClient, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        self.config = config
        self.client = client
        self._rules = FakeClient()
        self._sleep, self._clock = sleep, clock
        self._resting: dict[str, float] = {}  # model -> time from which it is tried again

    # ---------- Models ----------

    def _models(self, task: Task) -> list[str]:
        """The primary and the fallback model of a task, without models that are resting."""
        wanted = dict.fromkeys(m for m in (self.config.tasks.of(task).model, self.config.fallback_model) if m)
        now = self._clock()
        return [m for m in wanted if self._resting.get(m, now) <= now]

    def _rest(self, model: str, seconds: float) -> None:
        self._resting[model] = self._clock() + seconds

    def status(self, task: Task = Task.COPILOT) -> GatewayStatus:
        if isinstance(self.client, FakeClient):
            return GatewayStatus(self.client.name, None, True)
        models = self._models(task)
        return GatewayStatus(self.client.name, models[0] if models else None, not models)

    # ---------- One logical call ----------

    def complete(self, db: Session, user, task: Task, messages: list[Message], tools: list[dict] | None = None,
                 schema: type[BaseModel] | None = None, prompt_id: str = "") -> LLMReply:
        """Ask the model. With ``schema`` the answer is JSON and ``reply.parsed`` the validated object.

        Structured output and tools cannot be combined (a limit of the provider): a call uses one of them.
        """
        if tools and schema:
            raise ValueError("Use either tools or a schema")
        if any(set(m) != {"role", "content"} or m["role"] not in ("system", "user", "assistant") for m in messages):
            raise ValueError("Only plain system, user and assistant messages are sent to a model")

        redactor = Redactor()
        safe = [{"role": m["role"], "content": redactor.redact(m["content"])} for m in messages]
        response_format = {"type": "json_object"} if schema else None

        tried = [] if isinstance(self.client, FakeClient) else self._ask_provider(task, safe, tools, response_format,
                                                                                  schema)
        if not tried or tried[-1].reply is None:
            tried.append(self._ask_rules(task, safe, tools, response_format, schema))
        for t in tried:
            self._audit(db, user, task, prompt_id, t)
        reply = tried[-1].reply
        if reply is None:
            raise RuntimeError(f"No offline rule answered the task '{task}'")

        reply.text = redactor.restore(reply.text)
        reply.tool_calls = [ToolCall(c.name, redactor.restore(c.arguments)) for c in reply.tool_calls]
        if schema:
            reply.parsed = schema.model_validate(redactor.restore(reply.parsed.model_dump()))
        return reply

    def _ask_rules(self, task, messages, tools, response_format, schema) -> _Tried:
        started = self._clock()
        try:
            reply = self._rules.chat(messages, tools, response_format, task=task)
            _check(reply, tools, schema)
        except LLMError as error:
            return _Tried(self._rules.name, RULES_MODEL, error.outcome, 1, self._clock() - started, error=error)
        return _Tried(self._rules.name, RULES_MODEL, "offline", 1, self._clock() - started, reply)

    def _ask_provider(self, task, messages, tools, response_format, schema) -> list[_Tried]:
        tried = []
        deadline = self._clock() + self.config.total_seconds
        models = self._models(task)
        for i, model in enumerate(models):
            # A slow primary model must leave time for the fallback model.
            budget = max(deadline - self._clock(), 0) / (len(models) - i)
            result = self._ask_model(model, budget, task, messages, tools, response_format, schema)
            tried.append(result)
            error = result.error
            if error is None:
                break
            log.warning("LLM %s/%s failed for %s: %s after %d attempt(s)", result.provider, model, task,
                        result.outcome, result.attempts)
            if isinstance(error, ProviderRejected):
                for m in models:
                    self._rest(m, self.config.cooldown_seconds)
                break
            if isinstance(error, ModelUnavailable):
                self._rest(model, self.config.model_gone_seconds)
            elif isinstance(error, TemporaryError) and error.outcome != INVALID_OUTPUT:
                self._rest(model, max(self.config.cooldown_seconds, error.retry_after or 0))
        return tried

    def _ask_model(self, model, budget, task, messages, tools, response_format, schema) -> _Tried:
        started = self._clock()
        attempts = 0
        while True:
            attempts += 1
            left = budget - (self._clock() - started)
            try:
                if self.config.log_payloads:
                    payload_log.info("LLM payload to %s/%s:\n%s", self.client.name, model, json.dumps(
                        {"messages": messages, "tools": tools}, ensure_ascii=False, indent=2))
                reply = self.client.chat(messages, tools, response_format, task=task, model=model,
                                         max_tokens=self.config.tasks.of(task).max_output_tokens,
                                         timeout=max(min(self.config.timeout_seconds, left), 0.1))
                _check(reply, tools, schema)
                return _Tried(self.client.name, model, "ok", attempts, self._clock() - started, reply)
            except LLMError as error:
                failed = error
            except Exception as error:  # an unexpected error of a client must not break the feature
                log.exception("Unexpected error of the LLM client")
                failed = TemporaryError(f"error_{type(error).__name__}")
            if isinstance(failed, TemporaryError) and attempts <= self.config.max_retries:
                backoff = self.config.backoff_seconds * 2 ** (attempts - 1) * random.uniform(0.8, 1.2)
                wait = max(failed.retry_after or 0, backoff)
                if self._clock() - started + wait < budget:
                    self._sleep(wait)
                    continue
            return _Tried(self.client.name, model, failed.outcome, attempts, self._clock() - started, error=failed)

    @staticmethod
    def _audit(db: Session, user, task: Task, prompt_id: str, t: _Tried) -> None:
        tokens_in, tokens_out = (t.reply.prompt_tokens, t.reply.completion_tokens) if t.reply else (0, 0)
        audit.record(db, "llm.call", user, "llm", None,
                     f"task={task} prompt={prompt_id or '-'} provider={t.provider} model={t.model} "
                     f"outcome={t.outcome} attempts={t.attempts} latency_ms={round(1000 * t.seconds)} "
                     f"tokens_in={tokens_in} tokens_out={tokens_out}", actor_email=None if user else "system")


def _check(reply: LLMReply, tools: list[dict] | None, schema: type[BaseModel] | None) -> None:
    """An answer the caller cannot use counts as a failed attempt."""
    offered = {t["function"]["name"] for t in tools or []}
    if any(c.name not in offered for c in reply.tool_calls) or not (reply.text or reply.tool_calls):
        raise TemporaryError(INVALID_OUTPUT)
    if schema:
        try:
            reply.parsed = schema.model_validate_json(reply.text)
        except ValidationError:
            raise TemporaryError(INVALID_OUTPUT) from None


# ---------- Construction ----------

def build_client(config: LLMConfig) -> LLMClient:
    """The client of the configured provider. Groq without an API key means offline mode."""
    if config.provider == "local":
        return ChatCompletionsClient("local", config.local_base_url, reasoning_effort=config.reasoning_effort)
    if config.provider == "groq" and config.api_key is not None:
        return ChatCompletionsClient("groq", config.groq_base_url, config.api_key.get_secret_value(),
                                     config.reasoning_effort)
    return FakeClient()


def build_gateway(settings: Settings) -> LLMGateway:
    config = settings.ai.llm
    if config.provider == "groq" and config.api_key is None:
        log.warning("GROQ_API_KEY is not set: the AI features run in offline mode (rules, no language model)")
    if config.log_payloads:
        log.warning("ai.llm.log_payloads is on: redacted LLM payloads are printed to the console (development only)")
    return LLMGateway(config, build_client(config))
