"""Types shared by the gateway and the LLM clients (AD-26).

``LLMClient`` is the strategy interface: Groq, an on-premise server and the rule-based offline client
implement the same ``chat`` method, so the rest of Module 4 does not know which one answers.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

Message = dict[str, str]  # {"role": "system" | "user" | "assistant", "content": "..."}


class Task(StrEnum):
    """What the model is asked to do. Each task has its own model and output limit in config.yaml."""

    COPILOT = "copilot"
    EXTRACTION = "extraction"
    EXPLANATION = "explanation"
    SENTIMENT = "sentiment"


@dataclass(frozen=True)
class ToolCall:
    """A tool the model proposes to use. Nothing is executed here: the caller validates it first (AD-30)."""

    name: str
    arguments: dict[str, Any]


@dataclass
class LLMReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    offline: bool = False  # answered by the rules, without a language model
    parsed: Any = None     # the validated object when the caller asked for a schema


class LLMClient(Protocol):
    name: str

    def chat(self, messages: list[Message], tools: list[dict] | None = None, response_format: dict | None = None,
             *, task: Task, model: str, max_tokens: int, timeout: float) -> LLMReply:
        """One call to the model. Raises an ``LLMError``; retrying is the gateway's job."""


class LLMError(Exception):
    """A call failed. ``outcome`` is written to the audit log, so it never contains content."""

    def __init__(self, outcome: str):
        super().__init__(outcome)
        self.outcome = outcome


class TemporaryError(LLMError):
    """Worth trying again: a timeout, a rate limit, a server error or an unusable answer."""

    def __init__(self, outcome: str, retry_after: float | None = None):
        super().__init__(outcome)
        self.retry_after = retry_after


class ModelUnavailable(LLMError):
    """The provider does not offer the model (any more): use the fallback model."""


class RequestRejected(LLMError):
    """The model refuses this request; the same request will not succeed on it."""


class ProviderRejected(LLMError):
    """The provider refuses us (e.g. a wrong key): no model of this provider will answer."""
