"""Check in code that every number in the reply appears in the data the tools returned."""

import json
import re

_DATE = re.compile(r"\b(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})\b")
_NUMBER = re.compile(r"(?<![A-Za-z\d.])\d+(?:,\d{3})*(?:\.\d+)?(?![A-Za-z\d])")
_LIST_MARKER = re.compile(r"^\s*\d{1,2}[.)]\s", re.M)


def numbers_in(text: str) -> list[str]:
    """Return the numbers in a text without thousands separators. Dates give their parts."""
    text = _LIST_MARKER.sub(" ", text)
    found: list[str] = []
    for match in _DATE.finditer(text):
        found.extend(str(int(part)) for part in match.groups())
    rest = _DATE.sub(" ", text)
    found.extend(number.replace(",", "") for number in _NUMBER.findall(rest))
    return found


def matches(written: str, value: float) -> bool:
    """True if `written` is `value`, possibly rounded to the decimals that were written."""
    decimals = len(written.partition(".")[2])
    return (
        abs(float(written) - abs(value)) <= 0.5 * 10**-decimals + 1e-9
        if decimals
        else (float(written) == abs(value) or float(written) == round(abs(value)))
    )


def ungrounded_numbers(reply: str, sources: list[object]) -> list[str]:
    """Return the numbers in the reply that appear in none of the sources."""
    known: set[float] = set()
    for source in sources:
        text = source if isinstance(source, str) else json.dumps(source, ensure_ascii=False)
        known.update(float(number) for number in numbers_in(text))
    return [n for n in dict.fromkeys(numbers_in(reply)) if not any(matches(n, v) for v in known)]
