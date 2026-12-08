"""Fixtures for Module 4 tests: the small company of the Module 2 tests, some policies, and a scripted model.

Without the ``model`` fixture the rule-based offline client answers. With it, the test decides what "the language
model" says – also things a manipulated model might say – and sees everything that would have left the system.
"""

import json

import pytest

from app.ai.llm.gateway import LLMGateway
from app.ai.llm.types import LLMReply, ToolCall
from app.config import LLMConfig
from tests.talent.conftest import as_person, candidate, company, open_posting  # noqa: F401  (shared fixtures)

ANNUAL = """# Annual leave

## Entitlement
Every employee has 14 working days of annual leave per calendar year.

## Carry-over
Up to 5 unused days can be carried over and must be used by the end of March.
"""
REMOTE = """# Remote work

## Days per week
Employees can work from home up to 2 days per week after agreeing the days with their manager.

## Equipment
The company provides a laptop and a headset. A one-time allowance covers a desk chair.
"""
EXPENSES = """# Travel expenses

## Receipts
Receipts must be submitted within 30 days of the trip. Expenses without a receipt are not refunded.
"""


class ScriptedModel:
    """A language model that says what the test tells it to, and remembers what it was sent."""

    name = "groq"

    def __init__(self):
        self.replies, self.payloads, self.tools = [], [], []

    def says(self, text):
        self.replies.append(LLMReply(text=text))

    def calls(self, tool, **arguments):
        self.replies.append(LLMReply(tool_calls=[ToolCall(tool, arguments)]))

    def chat(self, messages, tools=None, response_format=None, *, task, model, max_tokens, timeout):
        self.payloads.append(json.dumps({"messages": messages, "tools": tools}, ensure_ascii=False))
        self.tools.append({t["function"]["name"] for t in tools or []})
        return self.replies.pop(0)

    @property
    def sent(self) -> str:
        """Everything that was sent to the model so far."""
        return "\n".join(self.payloads)


@pytest.fixture
def model(app, client) -> ScriptedModel:
    scripted = ScriptedModel()
    app.state.llm = LLMGateway(LLMConfig(max_retries=0), scripted, sleep=lambda _seconds: None)
    return scripted


@pytest.fixture
def policies(client, company, as_person) -> dict[str, int]:  # noqa: F811
    as_person(company.hr)
    ids = {}
    for title, content in (("Annual Leave Policy", ANNUAL), ("Remote Work Policy", REMOTE),
                           ("Expense Policy", EXPENSES)):
        response = client.post("/api/policies", json={"title": title, "category": "Work", "content": content})
        assert response.status_code == 201, response.text
        ids[title] = response.json()["id"]
    return ids


@pytest.fixture
def ask(client):
    """Ask the Copilot and return the whole reply; the conversation goes on when its id is given."""

    def _ask(message, conversation_id=None, status=200):
        response = client.post("/api/copilot/ask", json={"message": message, "conversation_id": conversation_id})
        assert response.status_code == status, response.text
        return response.json()

    return _ask
