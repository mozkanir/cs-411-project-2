"""Removes personal identifiers from text before it reaches a language model (NFR-PRV-12, AD-28).

The gateway runs every message through a ``Redactor``, so no feature can skip it. Values are replaced by
numbered labels such as ``[EMAIL_1]``. The mapping stays in memory for the one call: when the answer
repeats a label, the gateway puts the value back for the user who typed it. The model never sees it.

Covered: Turkish national ID numbers, IBANs, payment cards, phone numbers and e-mail addresses. Detection
leans towards hiding too much: an 11-digit number is hidden even if its check digits are wrong.
Names are not covered here; see ``pseudonyms.py``.
"""

import re

_S = r"[  ‑–-]"  # separators people type inside a number: spaces and dashes
_P = r"[  ().‑–-]*"  # … inside a phone number

_EMAIL = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
_TR_IBAN = re.compile(rf"(?<![^\W_])TR{_S}?\d{{2}}(?:{_S}?\d){{10,30}}(?!\d)", re.IGNORECASE)
_IBAN = re.compile(rf"(?<![^\W_])[A-Z]{{2}}\d{{2}}(?:{_S}?[A-Z0-9]){{11,30}}", re.IGNORECASE)
_CARD = re.compile(rf"(?<!\d)(?:\d{{4}}{_S}?\d{{4}}{_S}?\d{{4}}{_S}?\d{{1,7}}"
                   rf"|3[47]\d{{2}}{_S}?\d{{6}}{_S}?\d{{5}})(?!\d)")
_NATIONAL_ID = re.compile(r"(?<!\d)(?:[1-9]\d{10}|[1-9]\d{2} \d{3} \d{3} \d{2})(?!\d)")
_PHONE = re.compile(
    rf"(?<![\d+])(?:"
    rf"(?:(?:(?:\+|00)?90|0){_P}[2-5]\d{{2}}|\(?5\d{{2}}){_P}\d{{3}}{_P}\d{{2}}{_P}\d{{2}}"  # Turkish numbers
    rf"|(?:\+|00)\d{{1,3}}(?:{_P}\d){{7,12}}"  # international numbers
    rf")(?!\d)")
_LABEL = re.compile(r"\[(?:EMAIL|IBAN|CARD|NATIONAL_ID|PHONE)_\d+\]")


def _valid_iban(value: str) -> bool:
    """The ISO 13616 checksum, used for foreign IBANs so that normal words are not hidden."""
    compact = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    if not 15 <= len(compact) <= 34 or sum(ch.isdigit() for ch in compact) < 10:
        return False
    return int("".join(str(int(ch, 36)) for ch in compact[4:] + compact[:4])) % 97 == 1


class Redactor:
    """Redacts the messages of one call; the same value always gets the same label."""

    def __init__(self) -> None:
        self._labels: dict[str, str] = {}  # value -> label
        self._counts: dict[str, int] = {}

    def _label(self, kind: str, value: str) -> str:
        if value not in self._labels:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            self._labels[value] = f"[{kind}_{self._counts[kind]}]"
        return self._labels[value]

    def _foreign_iban(self, match: re.Match) -> str:
        # The pattern may run on into the next words: find the longest valid beginning.
        text = match.group()
        for end in range(len(text), 14, -1):
            if text[end - 1].isalnum() and _valid_iban(text[:end]):
                return self._label("IBAN", text[:end]) + text[end:]
        return text

    def redact(self, text: str) -> str:
        text = _EMAIL.sub(lambda m: self._label("EMAIL", m.group()), text)
        text = _TR_IBAN.sub(lambda m: self._label("IBAN", m.group()), text)
        text = _IBAN.sub(self._foreign_iban, text)
        text = _CARD.sub(lambda m: self._label("CARD", m.group()), text)
        text = _NATIONAL_ID.sub(lambda m: self._label("NATIONAL_ID", m.group()), text)
        return _PHONE.sub(lambda m: self._label("PHONE", m.group()), text)

    def restore(self, value):
        """Put the values of this call back into a text, or into the strings of a list or dict."""
        if isinstance(value, str):
            values = {label: original for original, label in self._labels.items()}
            return _LABEL.sub(lambda m: values.get(m.group(), m.group()), value)
        if isinstance(value, list):
            return [self.restore(v) for v in value]
        if isinstance(value, dict):
            return {k: self.restore(v) for k, v in value.items()}
        return value


def redact(text: str) -> str:
    """Redact a single text when the values are not needed again."""
    return Redactor().redact(text)
