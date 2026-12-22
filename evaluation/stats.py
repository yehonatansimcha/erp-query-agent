"""Success rate, Wilson interval, comparison and request budget (guidelines p.6)."""

import math
from itertools import combinations

KINDS = ("regular", "edge", "no_answer")


def wilson(correct: int, runs: int, z: float = 1.96) -> tuple[float, float]:
    """Return the 95% Wilson interval of a success probability."""
    if runs == 0:
        return 0.0, 1.0
    p = correct / runs
    centre = p + z * z / (2 * runs)
    margin = z * math.sqrt(p * (1 - p) / runs + z * z / (4 * runs * runs))
    scale = 1 + z * z / runs
    return max(0.0, (centre - margin) / scale), min(1.0, (centre + margin) / scale)


def summarize(records: list[dict]) -> dict:
    """Return c/R in total and per kind, the interval, failures and mean cost of a run."""
    correct = sum(r["correct"] for r in records)
    runs = len(records)
    failures: dict[str, int] = {}
    for record in records:
        if not record["correct"]:
            failures[record["failure"]] = failures.get(record["failure"], 0) + 1
    by_kind = {}
    for kind in KINDS:
        group = [r["correct"] for r in records if r["kind"] == kind]
        by_kind[kind] = {"correct": sum(group), "runs": len(group)}
    low, high = wilson(correct, runs)
    return {
        "correct": correct,
        "runs": runs,
        "rate": round(correct / runs, 3) if runs else None,
        "wilson": [round(low, 3), round(high, 3)],
        "by_kind": by_kind,
        "failures": failures,
        "requests_per_run": round(sum(r["requests"] for r in records) / runs, 2) if runs else 0,
        "tokens_per_run": round(sum(r["tokens"] for r in records) / runs) if runs else 0,
    }


def days_needed(
    summary: dict, requests_per_day: int | None, tokens_per_day: int | None
) -> int | None:
    """Return how many days (or keys) R*M requests need, or None if no quota is known."""
    needs = []
    if requests_per_day:
        needs.append(summary["runs"] * summary["requests_per_run"] / requests_per_day)
    if tokens_per_day and summary["tokens_per_run"]:
        needs.append(summary["runs"] * summary["tokens_per_run"] / tokens_per_day)
    return math.ceil(max(needs)) if needs else None


def compare(summaries: dict[str, dict]) -> list[str]:
    """Interpret each pair of intervals the way the guidelines require."""
    lines = []
    for (a, first), (b, second) in combinations(summaries.items(), 2):
        if first["wilson"][0] > second["wilson"][1]:
            lines.append(f"הרווחים לא חופפים: {a} טוב יותר מ-{b} באופן ברור.")
        elif second["wilson"][0] > first["wilson"][1]:
            lines.append(f"הרווחים לא חופפים: {b} טוב יותר מ-{a} באופן ברור.")
        else:
            lines.append(
                f"הרווחים של {a} ו-{b} חופפים: בסט בגודל הזה אי אפשר לקבוע שאחד מהם טוב יותר. "
                "הבחירה נעשית לפי שאר הקריטריונים בטבלת הבחירה."
            )
    return lines
