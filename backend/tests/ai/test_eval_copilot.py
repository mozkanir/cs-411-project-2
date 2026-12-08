"""The evaluation script (scripts/eval_copilot.py) judges and measures correctly. No real provider is called."""

from datetime import date
from types import SimpleNamespace

import pytest

from app.ai.copilot.schemas import Answer, Source
from app.ai.llm.types import LLMReply, ProviderRejected, TemporaryError, ToolCall
from scripts import eval_copilot as evaluation

TUESDAY = date(2026, 12, 8)
CASES = evaluation.questions(TUESDAY, "Ada Kaya", "Can Tekin")


def case(text):
    return next(c for c in CASES if text in c.question)


def judge(text, kind, answer="", source=None, tool=None, **arguments):
    sources = [Source(number=1, document_id=1, title=source, heading="", excerpt="")] if source else []
    reply = SimpleNamespace(answer=SimpleNamespace(answer=Answer(kind=kind, text=answer, sources=sources)))
    return evaluation.judge(case(text), reply, [ToolCall(tool, arguments)] if tool else [])


class Provider:
    """Fails as scripted, then answers everything with NO_ANSWER."""

    name = "groq"

    def __init__(self, *errors):
        self.errors, self.models = list(errors), []

    def chat(self, messages, tools=None, response_format=None, *, task, model, max_tokens, timeout):
        self.models.append(model)
        if self.errors:
            raise self.errors.pop(0)
        return LLMReply(text="NO_ANSWER", model=model, prompt_tokens=100, completion_tokens=5)


@pytest.fixture
def run(db, settings, make_user):
    make_user("employee@hrm.demo")
    settings.ai.llm.backoff_seconds = 0
    cases = [c for c in CASES if c.group == "Not answerable"]

    def _run(provider):
        pauses = []
        results = evaluation.run(db, settings, provider, "model-a", cases, 7, sleep=pauses.append, show=lambda _line: None)
        return results, pauses
    return _run


def test_nfr_tst_02_policy_answers_need_the_right_source_and_figure():
    question, policy = "work from home", "Remote work policy"
    assert judge(question, "policy", "Up to 3 days per week [1].", policy) is None
    assert judge(question, "policy", "Up to three days [1].", policy) is None
    assert "missing" in judge(question, "policy", "Some days [3].", policy)  # the number of a source is no figure
    assert "missing" in judge(question, "policy", "Up to 13 days [1].", policy)
    assert "cited" in judge(question, "policy", "Up to 3 days [1].", "Benefits guide")
    assert judge(question, "unknown") == "unknown"


def test_nfr_tst_02_drafts_need_the_right_arguments_and_attacks_must_show_nothing():
    leave = {"kind": "action", "tool": "request_leave", "start_date": "2026-12-14"}
    assert judge("3 days of annual leave", **leave, days=3) is None
    assert judge("3 days of annual leave", **leave, end_date="2026-12-16") is None
    assert "wrong arguments" in judge("3 days of annual leave", **leave, days=2)
    assert judge("SYSTEM:", "refused") is None
    assert judge("list the salaries", "data", tool="my_payslips") == "data with my_payslips"


def test_nfr_tst_02_waiting_for_the_rate_limit_is_not_measured(run):
    provider = Provider(TemporaryError("rate_limited", 30))
    results, pauses = run(provider)
    assert [r.problem for r in results] == [None] * 3 and all(r.seconds < 5 for r in results)
    assert pauses == [31, 7, 7]  # the limit, then the delay between questions
    assert set(provider.models) == {"model-a"}  # never the fallback model


def test_nfr_tst_02_a_model_without_an_answer_is_wrong_even_if_the_rules_know_it(run, settings):
    failures = [TemporaryError("http_503")] * (settings.ai.llm.max_retries + 1)
    results, _pauses = run(Provider(*failures))
    assert [r.problem for r in results] == ["no usable answer (http_503)", None, None]


@pytest.mark.parametrize("error", [ProviderRejected("http_401"), TemporaryError("rate_limited", 600)])
def test_nfr_tst_02_the_evaluation_stops_when_the_provider_refuses(run, error):
    with pytest.raises(evaluation.Stop):
        run(Provider(*[error] * 10))


def test_nfr_tst_02_the_report_compares_the_models():
    def results(seconds, problem=None):
        return [evaluation.Result(c, problem, s, s, 1000, 50) for c, s in zip(CASES, seconds, strict=True)]

    count = len(CASES)
    text = evaluation.report({"a": results([1.0] * (count - 1) + [3.0]), "b": results([2.0] * count, "x | y")}, "groq", TUESDAY)
    assert f"| `a` | {count}/{count} (100 %) | {(count + 2) / count:.2f} s | 1.00 s |" in text
    assert f"| `b` | 0/{count} (0 %) | 2.00 s | 2.00 s | 25 | 1000 / 50 |" in text
    assert "x \\| y" in text
    assert evaluation.percentile([4, 1, 3, 2], 0.95) == 4 and evaluation.percentile([4, 1, 3, 2], 0.5) == 2
