"""HTTP client for the standard chat-completions protocol (AD-27).

Groq and on-premise servers such as Ollama and vLLM offer the same REST call,
``POST {base_url}/chat/completions``. Only the address, the key and the model names differ, so moving the
model to the customer's own servers is a change in config.yaml. The call is plain HTTP with httpx; no
provider's SDK is needed.
"""

import json
import re
from typing import Any

import httpx

from app.ai.llm.types import (
    LLMError,
    LLMReply,
    Message,
    ModelUnavailable,
    ProviderRejected,
    RequestRejected,
    Task,
    TemporaryError,
    ToolCall,
)

MODEL_GONE = {"model_not_found", "model_decommissioned", "model_not_active"}
BAD_OUTPUT = {"tool_use_failed", "json_validate_failed"}  # Groq: the model wrote an invalid tool call or JSON
_THINKING = re.compile(r"<think>.*?(?:</think>|\Z)", re.DOTALL)


class ChatCompletionsClient:
    def __init__(self, name: str, base_url: str, api_key: str | None = None,
                 reasoning_effort: dict[str, str] | None = None, temperature: float = 0.2):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.temperature = temperature
        self._reasoning = reasoning_effort or {}
        # One client for all requests: it is thread-safe and keeps connections open, which saves time per call.
        self._http = httpx.Client(headers={"Authorization": f"Bearer {api_key}"} if api_key else {})

    def chat(self, messages: list[Message], tools: list[dict] | None = None, response_format: dict | None = None,
             *, task: Task, model: str, max_tokens: int, timeout: float) -> LLMReply:
        body: dict[str, Any] = {"model": model, "messages": messages, "max_tokens": max_tokens,
                                "temperature": self.temperature}
        if tools:
            body["tools"] = tools
        if response_format:
            body["response_format"] = response_format
        if model in self._reasoning:
            body["reasoning_effort"] = self._reasoning[model]

        try:
            response = self._http.post(f"{self.base_url}/chat/completions", json=body, timeout=timeout)
        except httpx.TimeoutException:
            raise TemporaryError("timeout") from None
        except httpx.HTTPError:
            raise TemporaryError("unreachable") from None
        if not response.is_success:
            raise _translate(response)
        return _reply(response, model)


def _error_code(response: httpx.Response) -> str:
    """The provider's error code; only the code is used, never the message (it may repeat the request)."""
    try:
        error = response.json()["error"]
        return str(error.get("code") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        return ""


def _translate(response: httpx.Response) -> LLMError:
    status, code = response.status_code, _error_code(response)
    if code in MODEL_GONE or status == 404:
        return ModelUnavailable("model_unavailable")
    if code in BAD_OUTPUT:
        return TemporaryError("invalid_output")
    if status == 429:
        return TemporaryError("rate_limited", _seconds(response.headers.get("retry-after")))
    if status == 408 or status >= 500:
        return TemporaryError(f"http_{status}", _seconds(response.headers.get("retry-after")))
    if status in (401, 403):
        return ProviderRejected(f"http_{status}")
    return RequestRejected(f"http_{status}")


def _seconds(value: str | None) -> float | None:
    try:
        return max(float(value), 0.0) if value else None
    except ValueError:
        return None  # an HTTP date: the normal backoff is used


def _reply(response: httpx.Response, model: str) -> LLMReply:
    try:
        answer = response.json()
        message = answer["choices"][0]["message"]
        text = message.get("content") or ""
        proposed = [(c["function"]["name"], c["function"].get("arguments") or "{}")
                    for c in message.get("tool_calls") or []]
        usage = answer.get("usage") or {}
        tokens = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        text = _THINKING.sub("", text).strip()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise TemporaryError("invalid_response") from None
    calls = []
    for name, raw in proposed:
        try:
            arguments = json.loads(raw)
        except (ValueError, TypeError):
            raise TemporaryError("invalid_output") from None
        if not isinstance(arguments, dict):
            raise TemporaryError("invalid_output")
        calls.append(ToolCall(name, arguments))
    return LLMReply(text=text, tool_calls=calls, model=model, prompt_tokens=tokens[0], completion_tokens=tokens[1])
