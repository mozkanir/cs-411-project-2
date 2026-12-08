"""Finds dates in text without a language model (offline rules of the Copilot and the document intake)."""

import re
from datetime import date, timedelta

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
          "december"]
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

_MONTH = "|".join(m[:3] for m in MONTHS)
_DATE = re.compile(
    rf"(?P<iso>\d{{4}}-\d{{2}}-\d{{2}})"
    rf"|(?P<d1>\d{{1,2}})[./](?P<m1>\d{{1,2}})[./](?P<y1>\d{{4}})"
    rf"|(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<m2>{_MONTH})[a-z]*(?:,? (?P<y2>\d{{4}}))?"
    rf"|(?P<m3>{_MONTH})[a-z]* (?P<d3>\d{{1,2}})(?:st|nd|rd|th)?(?:,? (?P<y3>\d{{4}}))?(?!\d)"
    rf"|(?P<word>\b(?:today|tomorrow|{'|'.join(DAYS)})\b)")


def find_dates(text: str, today: date) -> list[date]:
    """The dates in a sentence. Without a year, the next day with that date is meant."""
    found = []
    for m in _DATE.finditer(text.lower()):
        try:
            if m["iso"]:
                found.append(date.fromisoformat(m["iso"]))
            elif m["word"]:
                if m["word"] in DAYS:
                    ahead = (DAYS.index(m["word"]) - today.weekday()) % 7 or 7
                else:
                    ahead = int(m["word"] == "tomorrow")
                found.append(today + timedelta(days=ahead))
            elif m["d1"]:
                found.append(date(int(m["y1"]), int(m["m1"]), int(m["d1"])))
            else:
                n = "2" if m["d2"] else "3"
                month = [name[:3] for name in MONTHS].index(m["m" + n]) + 1
                day, year = int(m["d" + n]), int(m["y" + n] or today.year)
                value = date(year, month, day)
                found.append(value if m["y" + n] or value >= today else date(year + 1, month, day))
        except ValueError:
            continue  # e.g. 31 February
    return found
