"""Redaction and pseudonyms: what never reaches a language model (NFR-PRV-12, NFR-PRV-13)."""

import pytest

from app.ai.llm.pseudonyms import Pseudonyms
from app.ai.llm.redaction import Redactor, redact


@pytest.mark.parametrize("value, label", [
    ("12345678901", "[NATIONAL_ID_1]"),
    ("123 456 789 01", "[NATIONAL_ID_1]"),
    ("TR330006100519786457841326", "[IBAN_1]"),
    ("TR33 0006 1005 1978 6457 8413 26", "[IBAN_1]"),
    ("tr33 0006 1005 1978 6457 8413 26", "[IBAN_1]"),
    ("DE89 3704 0044 0532 0130 00", "[IBAN_1]"),
    ("4111 1111 1111 1111", "[CARD_1]"),
    ("4111-1111-1111-1111", "[CARD_1]"),
    ("378282246310005", "[CARD_1]"),
    ("+90 532 123 45 67", "[PHONE_1]"),
    ("0532 123 45 67", "[PHONE_1]"),
    ("0 (532) 123 4567", "[PHONE_1]"),
    ("05321234567", "[PHONE_1]"),
    ("5321234567", "[PHONE_1]"),
    ("0312 290 40 00", "[PHONE_1]"),
    ("+44 20 7946 0958", "[PHONE_1]"),
    ("ayse.kaya+hr@company.com.tr", "[EMAIL_1]"),
])
def test_nfr_prv_12_identifiers_are_redacted_inside_a_sentence(value, label):
    assert redact(f"My number is {value} as you know.") == f"My number is {label} as you know."


@pytest.mark.parametrize("text", [
    "I need leave from 2026-12-14 to 2026-12-16, so 3 days.",
    "Rest 14.12.2026 16.12.2026, report no 4821.",
    "Employee E00042 earns 62.500,00 TRY in 2026.",
    "Can I carry over 5 of my 14 days to 2027?",
    "Is AB12 the code of this form that I need to send?",
])
def test_nfr_prv_12_dates_amounts_and_words_stay_readable(text):
    assert redact(text) == text


def test_nfr_prv_12_values_return_to_the_user_but_unknown_labels_do_not():
    redactor = Redactor()
    safe = redactor.redact("Use a@x.com, not b@x.com. Again: a@x.com")
    assert safe == "Use [EMAIL_1], not [EMAIL_2]. Again: [EMAIL_1]"
    assert redactor.restore({"to": "[EMAIL_2]", "list": ["[EMAIL_1]", "[IBAN_1]"], "n": 3}) == {
        "to": "b@x.com", "list": ["a@x.com", "[IBAN_1]"], "n": 3}


def test_nfr_prv_13_people_become_labels_and_are_mapped_back():
    people = Pseudonyms()
    assert people.add(17, "Ayşe Kaya") == "Person A"
    assert people.add(4, "Can Tekin") == "Person B"
    assert people.add(17, "Ayşe Kaya") == "Person A"
    text = people.encode("Ayşe Kaya is ready; can tekin needs training.")
    assert text == "Person A is ready; Person B needs training."
    assert people.decode("Person B, then Person A. Person C is unknown.") == \
        "Can Tekin, then Ayşe Kaya. Person C is unknown."
    assert people.person_id("Person B") == 4 and people.person_id("Person C") is None


def test_nfr_prv_13_more_than_26_people_get_distinct_labels():
    people = Pseudonyms()
    labels = [people.add(i, f"Name{i} Test") for i in range(30)]
    assert len(set(labels)) == 30 and labels[26] == "Person AA"
    assert people.decode("Person AA and Person A") == "Name26 Test and Name0 Test"
