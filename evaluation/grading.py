"""is_correct: decides in code, not by eye and not by another model, if a run succeeded."""

import re

from erp_agent.agent import Turn
from erp_agent.db import Database
from erp_agent.grounding import matches, numbers_in
from evaluation.questions import Question

_ASSUMPTION = re.compile(r"הנחה|הנחתי|בהנחה")
_NONE = re.compile(r"\b(לא|אין|אפס)\b")


def is_correct(question: Question, turn: Turn, database: Database) -> tuple[bool, str]:
    """Return (correct, reason). The reason is empty for a correct run."""
    if turn.status not in question.statuses:
        return False, f"status {turn.status}, expected {' or '.join(question.statuses)}"
    if turn.ungrounded:
        return False, f"numbers without a source: {', '.join(turn.ungrounded)}"
    if turn.status != "ANSWER":
        return True, ""
    if question.assumption and not _ASSUMPTION.search(turn.answer):
        return False, "the assumption is not stated"
    if question.says and not any(text.lower() in turn.answer.lower() for text in question.says):
        return False, f"the reply does not mention {question.says[0]}"
    if turn.final_query is None:
        return False, "no query succeeded"
    if not question.sql:
        raise ValueError(f"{question.id} accepts ANSWER but has no reference query")
    shown = turn.final_query.result
    if shown["truncated"]:
        return False, "the result is truncated"
    reasons = []
    for sql in question.sql:
        expected = database.select(sql)["rows"]
        rows = shown["rows"][:1] if question.top_only else shown["rows"]
        if question.largest:
            reason = _compare_largest(expected, rows)
        else:
            reason = _compare(expected, rows, question.ordered)
        if not reason and len(expected) == 1:
            reason = _missing_in_text(expected[0], turn.answer)
        if not reason:
            return True, ""
        reasons.append(reason)
    return False, reasons[0]


def _compare(expected: list[list], shown: list[list], ordered: bool) -> str:
    """Every expected row must match one shown row, and no other rows may appear."""
    if len(shown) != len(expected):
        return f"{len(shown)} rows, expected {len(expected)}"
    if ordered:
        pairs = zip(expected, shown, strict=True)
        return "" if all(_row_matches(e, s) for e, s in pairs) else "different values or order"
    left = list(shown)
    for row in expected:
        match = next((other for other in left if _row_matches(row, other)), None)
        if match is None:
            return f"no row with {row}"
        left.remove(match)
    return ""


def _compare_largest(ranking: list[list], shown: list[list]) -> str:
    """The shown rows, however many, must be the largest rows of the ranking.

    The last value of a ranking row is its measure. Rows that tie for the last place are
    interchangeable, and the order on the screen does not matter.
    """
    if not 2 <= len(shown) <= len(ranking):
        return f"{len(shown)} rows, expected 2 to {len(ranking)}"
    smallest = ranking[len(shown) - 1][-1]
    allowed = [row for row in ranking if row[-1] >= smallest]
    for row in shown:
        match = next((other for other in allowed if _row_matches(other, row)), None)
        if match is None:
            return f"{row} is not one of the {len(shown)} largest"
        allowed.remove(match)
    if any(row[-1] > smallest for row in allowed):
        return "a larger row is missing"
    return ""


def _row_matches(expected: list, shown: list) -> bool:
    """Each expected value must appear in the row. Extra columns are allowed."""
    left = list(shown)
    for value in expected:
        match = next((i for i, other in enumerate(left) if _same(value, other)), None)
        if match is None:
            return False
        left.pop(match)
    return True


def _same(expected: object, shown: object) -> bool:
    if isinstance(expected, str):
        # A name may be shown inside a longer text, such as "Nancy Davolio".
        return isinstance(shown, str) and expected.strip().lower() in shown.lower()
    if isinstance(shown, str):
        try:
            shown = float(shown)
        except ValueError:
            return False
    if expected is None or shown is None:
        return expected is shown
    # Money and percentages may be rounded to 2 decimals; whole numbers must be exact.
    return abs(float(expected) - float(shown)) <= (0 if isinstance(expected, int) else 0.0051)


def _missing_in_text(row: list, answer: str) -> str:
    """For a one-row result, the sentence itself must state the numbers."""
    written = numbers_in(answer)
    for value in row:
        if value == 0 and _NONE.search(answer):
            continue  # "no orders were received" states zero in words
        if isinstance(value, (int, float)) and not any(matches(n, value) for n in written):
            return f"the reply does not state {value}"
    return ""


def failure_type(question: Question, turn: Turn) -> str:
    """Suggest one of the four failure classes of guidelines p.6. A person must review it."""
    if turn.ungrounded or (question.kind == "no_answer" and turn.status == "ANSWER"):
        return "invented_answer"
    if not turn.steps:
        return "no_tool_call"
    if question.sql and turn.final_query is None:
        return "wrong_tool"
    return "wrong_argument"
