"""Replaces people by labels before a language model sees them (NFR-PRV-13, AD-28).

``Person A``, ``Person B``, … stand for employees during one call. Labels follow the order in which
people are added, so a label says nothing about the person. ``decode`` maps an answer back.
"""

import re

_LABEL = re.compile(r"\bPerson ([A-Z]{1,3})\b")


def _letters(index: int) -> str:
    """0 → A, 25 → Z, 26 → AA."""
    out, index = "", index + 1
    while index:
        index, rest = divmod(index - 1, 26)
        out = chr(65 + rest) + out
    return out


class Pseudonyms:
    def __init__(self) -> None:
        self._label_of: dict[int, str] = {}
        self._name_of: dict[str, str] = {}

    def add(self, person_id: int, full_name: str) -> str:
        """The label of a person; the same person always gets the same label."""
        if person_id not in self._label_of:
            label = f"Person {_letters(len(self._label_of))}"
            self._label_of[person_id] = label
            self._name_of[label] = full_name
        return self._label_of[person_id]

    def encode(self, text: str) -> str:
        """Replace the full names of the added people in a text."""
        for label, name in sorted(self._name_of.items(), key=lambda x: -len(x[1])):
            text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", label, text, flags=re.IGNORECASE)
        return text

    def decode(self, text: str) -> str:
        return _LABEL.sub(lambda m: self._name_of.get(m.group(), m.group()), text)

    def person_id(self, label: str) -> int | None:
        return next((i for i, known in self._label_of.items() if known == label), None)
