"""The rule-based client: deterministic, without a language model and without a network (AD-26, AD-34).

It has two jobs. Automated tests use it instead of a real provider, and the running system falls back to
it when no API key is configured or the provider fails ("offline mode"), so every feature keeps working
with simpler answers.

Each feature registers the rule that answers its task from the same messages a model would get:

    @rule(Task.SENTIMENT)
    def offline(messages, tools, response_format) -> LLMReply: ...
"""

from collections.abc import Callable

from app.ai.llm.types import LLMReply, Message, RequestRejected, Task

Rule = Callable[[list[Message], list[dict] | None, dict | None], LLMReply]
RULES: dict[Task, Rule] = {}
MODEL = "rules"


def rule(task: Task) -> Callable[[Rule], Rule]:
    def register(function: Rule) -> Rule:
        RULES[task] = function
        return function
    return register


class FakeClient:
    name = "fake"

    def chat(self, messages: list[Message], tools: list[dict] | None = None, response_format: dict | None = None,
             *, task: Task, model: str = MODEL, max_tokens: int = 0, timeout: float = 0) -> LLMReply:
        if task not in RULES:
            raise RequestRejected("no_rule")
        reply = RULES[task](messages, tools, response_format)
        reply.model, reply.offline = MODEL, True
        return reply
