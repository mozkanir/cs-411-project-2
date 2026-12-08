"""Sentiment and topics of free-text answers (FR-AI-21).

A text goes to the model without its survey, department or response, in random order, with identifiers (gateway) and
names of employees removed. What comes back is a sentiment and topics from a fixed list, so a topic can never repeat
what somebody wrote. Without a model, or for a text the model left out, a word list decides.
"""

import json
import re
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.llm import prompts
from app.ai.llm.fake import rule
from app.ai.llm.gateway import LLMGateway
from app.ai.llm.types import LLMReply, Task
from app.database import fold

TOPICS = {
    "workload": "workload overtime hours stress stressful deadline deadlines pressure understaffed busy burnout",
    "management": "manager managers management lead leader leadership supervisor boss decisions",
    "pay and benefits": "pay salary salaries bonus benefits insurance compensation raise meal",
    "career and learning": "career promotion training trainings learning growth learn course courses mentoring develop",
    "communication": "communication information informed transparency meeting meetings feedback listen unclear",
    "team and culture": "team teams colleague colleagues culture atmosphere respect friendly together",
    "flexibility": "flexible flexibility remote home hybrid balance schedule",
    "tools and workplace": "tools laptop computer software system systems office equipment noise desk",
    "recognition": "recognition recognised recognized appreciated appreciation thanks valued credit",
}
POSITIVE = set("good great excellent happy love like enjoy helpful supportive friendly proud better improved fair clear "
               "flexible motivated motivating satisfied thankful appreciated valued comfortable open best nice fun "
               "interesting respectful trust balanced".split())
NEGATIVE = set("bad poor stressful stress unhappy hate slow unfair unclear worse worst overworked tired exhausted lack "
               "lacking missing low problem problems difficult frustrating frustrated ignored burnout understaffed noisy "
               "outdated boring disappointed pressure chaotic overtime".split())
NEGATIONS = {"not", "no", "never", "hardly", "without", "isn't", "don't", "doesn't", "aren't", "wasn't", "can't"}
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")


class Tag(BaseModel):
    id: int
    sentiment: Literal["positive", "neutral", "negative"]
    topics: list[str] = Field(default_factory=list, max_length=20)


class Tags(BaseModel):
    answers: list[Tag]


def mask_names(text: str, names: set[str]) -> str:
    """Hides capitalised words that are a first or last name of an employee (``names`` are folded)."""
    return _WORD.sub(lambda m: "[NAME]" if m.group()[0].isupper() and fold(re.split("['’]", m.group())[0]) in names
                     else m.group(), text)


def by_words(answer_id: int, text: str) -> Tag:
    """The classification without a language model: counts words and turns them around after a negation."""
    words = [w.lower().replace("’", "'") for w in _WORD.findall(text)]
    score = 0
    for i, word in enumerate(words):
        value = (word in POSITIVE) - (word in NEGATIVE)
        score += -value if NEGATIONS & set(words[max(i - 2, 0):i]) else value
    topics = [topic for topic, keywords in TOPICS.items() if set(keywords.split()) & set(words)]
    return Tag(id=answer_id, sentiment="positive" if score > 0 else "negative" if score < 0 else "neutral", topics=topics[:3])


@rule(Task.SENTIMENT)
def offline(messages, _tools, _response_format) -> LLMReply:
    answers = json.loads(messages[-1]["content"])["answers"]
    return LLMReply(text=Tags(answers=[by_words(a["id"], a["text"]) for a in answers]).model_dump_json())


def classify(db: Session, llm: LLMGateway, user, texts: list[str], names: set[str]) -> tuple[list[Tag], bool]:
    """One tag per text, in the same order, and whether the word list was used for any of them."""
    safe = [mask_names(t, names) for t in texts]
    prompt = prompts.load("sentiment", topics=", ".join(TOPICS))
    reply = llm.complete(db, user, Task.SENTIMENT, [
        {"role": "system", "content": prompt.text},
        {"role": "user", "content": json.dumps({"answers": [{"id": i, "text": t} for i, t in enumerate(safe, start=1)]},
                                               ensure_ascii=False)}], schema=Tags, prompt_id=prompt.id)
    found = {t.id: t for t in reply.parsed.answers}
    tags = [found.get(i) or by_words(i, t) for i, t in enumerate(safe, start=1)]
    for tag in tags:
        tag.topics = [t for t in dict.fromkeys(tag.topics) if t in TOPICS][:3]
    return tags, reply.offline or len(found.keys() & set(range(1, len(safe) + 1))) < len(safe)
