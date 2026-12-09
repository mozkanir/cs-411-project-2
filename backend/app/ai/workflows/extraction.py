"""Reads the dates of a medical report without sending the report (FR-AI-13, NFR-PRV-12, AD-28).

A medical report is health data. ``minimise`` therefore decides what a language model may see, before the normal
redaction of the gateway:

- lines with a date or a number of days, in which only words of a fixed list survive ("10 days of rest from
  03.12.2026"); every other word, and so a diagnosis, becomes "_";
- the line with the hospital or clinic, unless it names a medical speciality;
- nothing else: no lines about the patient, no diagnosis, no treatment.

Limitation: the name of the institution is free text, and an unknown speciality in it would not be recognised. A
company that does not accept this runs the extraction on its own server (``provider: local``).
"""

import re
from datetime import date

from sqlalchemy.orm import Session

from app.ai.dates import MONTHS, find_dates
from app.ai.llm import prompts
from app.ai.llm.fake import rule
from app.ai.llm.gateway import LLMGateway
from app.ai.llm.types import LLMReply, Task
from app.ai.workflows.schemas import SickNoteFields
from app.database import fold

MAX_LINES = 12

# All patterns are used on folded text: lower case, without Turkish letters.
_PERSONAL = re.compile(r"\b(patient|name|surname|birth|born|dob|age|insurance|national|identity|address|phone|"
                       r"hasta|ad|adi|soyad\w*|dogum\w*|yas\w*|sigorta\w*|kimlik|adres\w*|telefon|t\.?c\.?)\b")
_CLINICAL = re.compile(
    r"diagnos|icd|symptom|complain|treat|therap|medicat|prescri|disease|illness|infect|surger|operation|pregnan|"
    r"oncolog|cancer|psych|mental|neurolog|cardio|heart|gyn|matern|fertil|urolog|addict|rehab|dermat|trauma|hiv|"
    r"tani\b|teshis|sikayet|tedavi|ilac|hastalik|enfeks|ameliyat|gebe|onkoloj|kanser|psikiyat|ruh|norolo|kardiyo|"
    r"kalp|kadin|dogum|uroloj|bagimli|rehabil|travma")
_INSTITUTION = re.compile(r"\b(hospital|clinic|medical cent(er|re)|health cent(er|re)|hastane\w*|klinig?k?\w*|"
                          r"tip merkezi|saglik ocagi|aile sagligi)\b")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[./]\d{1,2}[./]\d{4}\b|\b\d{1,2}(st|nd|rd|th)? (" +
                   "|".join(m[:3] for m in MONTHS) + r")")
_REST = re.compile(r"\b(rest|unfit|incapacity|sick leave|off work|istirahat\w*)\b")
_DAYS = re.compile(r"\b(\d{1,3})\)?\s*(?:\(\w+\)\s*)?(?:calendar |working |rest )*(?:days?|gun\w*)\b")
_ISSUED = re.compile(r"\b(issued?|report date|date of (the )?report|rapor tarihi|duzenlen\w*)\b")

_ALLOWED = set("""
a and are at be by date dates day days duration end ending ends first for from has in incapacity inclusive is issue issued
last leave needs no number of off on period report rest return returns sick start starting starts the through till to
total unfit until was with work working calendar
baslangic bitis bitimi gun gunu gunluk istirahat rapor raporu sure suresi tarih tarihi tarihinden tarihinde tarihine
tarihleri arasinda kadar itibaren is basi ve ile duzenlenme toplam uygundur
""".split()) | set(MONTHS) | {m[:3] for m in MONTHS}


_CODE = re.compile(r"\b[^\W\d_]\d\w*(?:\.\w+)?")  # e.g. the ICD code of a diagnosis
_TOKEN = re.compile(
    r"(?P<keep>\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[./]\d{1,2}[./]\d{4}\b"  # dates
    r"|\b\d{1,2}(?:st|nd|rd|th)?(?= (?:" + "|".join(m[:3] for m in MONTHS) + r"))"  # 7 in "7 December"
    r"|\b(?:19|20)\d{2}\b(?!\.\d)"  # a year
    r"|\b\d{1,3}(?=\)?\s*(?:\(\w+\)\s*)?(?:calendar |working |rest )*(?:days?|g[uü]n)))"  # a number of days
    r"|(?P<word>[^\W\d_]+)|(?P<other>\d[\d.,]*)", re.IGNORECASE)


def _mask(line: str) -> str:
    """Keep dates, day counts, punctuation and the words of the list. Everything else becomes "_"."""
    masked = _TOKEN.sub(lambda m: m[0] if m["keep"] or (m["word"] and fold(m["word"]) in _ALLOWED) else "_",
                        _CODE.sub("_", line))
    return re.sub(r"_(?:[\s,;:/()&'’-]*_)+", "_", masked).strip()


def minimise(text: str) -> str:
    """The only part of a report that is sent to a language model."""
    kept = []
    for piece in re.split(r"\n+|(?<=[.;!?])\s+(?=\D)", text):
        piece = " ".join(piece.split())
        folded = fold(piece)
        clinical = _CLINICAL.search(folded)
        if not piece or _PERSONAL.search(folded) or (clinical and not _REST.search(folded)):
            continue
        if _INSTITUTION.search(folded) and not clinical and not _DATE.search(folded):
            kept.append(f"Issuer: {piece[:120]}")
        elif _DATE.search(folded) or _DAYS.search(folded):
            kept.append(_mask(piece[:300]))
    return "\n".join(kept[:MAX_LINES])


def read_sick_note(db: Session, llm: LLMGateway, user, text: str) -> tuple[SickNoteFields, bool]:
    """(fields, read offline). Nothing is asked when the report contains no usable line."""
    lines = minimise(text)
    if not lines:
        return SickNoteFields(), True
    prompt = prompts.load("sick_note")
    reply = llm.complete(db, user, Task.EXTRACTION, schema=SickNoteFields, prompt_id=prompt.id, messages=[
        {"role": "system", "content": prompt.text}, {"role": "user", "content": lines}])
    return reply.parsed, reply.offline


@rule(Task.EXTRACTION)
def offline(messages, _tools, _response_format) -> LLMReply:
    """The same fields without a language model."""
    fields, issued = SickNoteFields(), None
    rest: list[date] = []   # dates on a line about the rest period ("rest … from 07.12.2026 to 09.12.2026")
    other: list[date] = []  # any other date, e.g. of the examination
    for line in messages[-1]["content"].splitlines():
        folded = fold(line)
        if line.startswith("Issuer: "):
            fields.issuer = fields.issuer or re.sub(r"^(issued by|hospital|clinic)\s*:\s*", "", line[8:], flags=re.I)
            continue
        dates = find_dates(folded, date.today())
        days = _DAYS.search(folded)
        if _ISSUED.search(folded) and len(dates) == 1:
            issued = issued or dates[0]
        elif _REST.search(folded) or days:
            rest += dates
        else:
            other += dates
        if days and fields.rest_days is None and 1 <= int(days[1]) <= 365:
            fields.rest_days = int(days[1])
    # The period comes from the rest line; other dates only complete it, so an earlier examination date is not
    # taken for the first or the last day.
    found = rest + [d for d in other if d not in rest]
    if found:
        fields.start_date = found[0]
        fields.end_date = next((d for d in found[1:] if d >= found[0]), None)
    elif issued and fields.rest_days:
        fields.start_date = issued
    return LLMReply(text=fields.model_dump_json())
