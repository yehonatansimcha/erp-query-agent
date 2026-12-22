"""Run the evaluation set on one or more models.

    python -m evaluation.run --models groq-gpt-oss-120b gemini-flash-lite --name first
    python -m evaluation.run --name first --report        (no requests, only the report)

Only the model changes between runs: same agent, prompt, tools and questions. Each question
starts a new conversation. Results are saved after every question. When the daily quota ends,
run the same command again tomorrow: finished questions are not repeated.
"""

import argparse
import hashlib
import json
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from data.download import ensure_database
from erp_agent.agent import run_agent
from erp_agent.config import load_models
from erp_agent.db import Database
from erp_agent.llm import ChatModel, ProviderError
from erp_agent.prompts import SYSTEM_PROMPT
from erp_agent.tools import TOOL_SCHEMAS
from evaluation.grading import failure_type, is_correct
from evaluation.questions import QUESTIONS, Question
from evaluation.stats import compare, days_needed, summarize

RESULTS = Path(__file__).resolve().parent / "results"


def fingerprint() -> str:
    """Identify the prompt, tools and questions, so different setups are never mixed."""
    setup = [SYSTEM_PROMPT, TOOL_SCHEMAS, [asdict(q) for q in QUESTIONS]]
    return hashlib.sha256(json.dumps(setup, ensure_ascii=False).encode()).hexdigest()[:12]


def run_one(question: Question, model: ChatModel, model_id: str, database: Database) -> dict:
    """Run and grade one question. ProviderError is not caught: it is not the agent's failure."""
    start = time.monotonic()
    turn = run_agent(question.text, model, database, model_id=model_id)
    correct, reason = is_correct(question, turn, database)
    return {
        "question_id": question.id,
        "kind": question.kind,
        "question": question.text,
        "correct": correct,
        "reason": reason,
        "failure": None if correct else failure_type(question, turn),
        "status": turn.status,
        "answer": turn.answer,
        "steps": [asdict(step) for step in turn.steps],
        "requests": turn.requests,
        "tokens": turn.tokens,
        "seconds": round(time.monotonic() - start, 1),
        "model": model.config.model,
        "setup": fingerprint(),
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def load(path: Path) -> list[dict]:
    """Read saved results and refuse results of a different prompt, tools or questions."""
    if not path.exists():
        return []
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if any(record["setup"] != fingerprint() for record in records):
        raise SystemExit(f"{path} was made with another prompt or question set. Use a new --name.")
    return records


def run_model(model_id: str, folder: Path, database: Database) -> bool:
    """Run the questions that have no result yet. Return False if the provider stopped us."""
    config = load_models()[model_id]
    path = folder / f"{model_id}.jsonl"
    done = {record["question_id"] for record in load(path)}
    pause = 60 / config.requests_per_minute if config.requests_per_minute else 0
    for question in QUESTIONS:
        if question.id in done:
            continue
        try:
            model = ChatModel(config)
            record = run_one(question, model, model_id, database)
        except ProviderError as exc:
            print(f"{model_id}: stopped at {question.id} ({exc}). Run the same command later.")
            return False
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(
            f"{model_id} {question.id} {'ok' if record['correct'] else 'FAIL ' + record['reason']}"
        )
        time.sleep(pause)
    return True


def report(folder: Path) -> str:
    """Build the comparison table from the saved results."""
    models = load_models()
    summaries, lines = {}, []
    for path in sorted(folder.glob("*.jsonl")):
        records = load(path)
        summary = summarize(records)
        config = models.get(path.stem)
        limits = (config.requests_per_day, config.tokens_per_day) if config else (None, None)
        summary["days_needed"] = days_needed(summary, *limits)
        summary["complete"] = len(records) == len(QUESTIONS)
        summaries[path.stem] = summary
        kinds = " | ".join(
            f"{group['correct']}/{group['runs']}" for group in summary["by_kind"].values()
        )
        low, high = summary["wilson"]
        partial = "" if summary["complete"] else " (חלקי)"
        lines.append(
            f"| {path.stem}{partial} | {summary['correct']}/{summary['runs']} "
            f"| [{low:.2f}, {high:.2f}] "
            f"| {kinds} | {summary['requests_per_run']} | {summary['days_needed'] or 'לא ידוע'} |"
        )
    (folder / "summary.json").write_text(
        json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    head = (
        "| מודל | c/R | וילסון 95% | רגילות | מקרי קצה | בלי תשובה | M ממוצע | ימים או מפתחות |\n"
        "|---|---|---|---|---|---|---|---|\n"
    )
    finished = {name: s for name, s in summaries.items() if s["complete"]}
    failures = [f"- {name}: {s['failures'] or 'אין'}" for name, s in summaries.items()]
    parts = [head + "\n".join(lines), "\n".join(compare(finished))]
    parts.append("כשלים לפי סיווג אוטומטי, לבדיקה ידנית:\n" + "\n".join(failures))
    text = "\n\n".join(part for part in parts if part) + "\n"
    (folder / "summary.md").write_text(text, encoding="utf-8")
    return text


def main() -> None:
    """Parse the command line and run."""
    parser = argparse.ArgumentParser(description="Evaluate the ERP agent")
    parser.add_argument("--name", required=True, help="folder name under evaluation/results")
    parser.add_argument("--models", nargs="+", choices=list(load_models()), default=[])
    parser.add_argument("--report", action="store_true", help="only rebuild the summary")
    args = parser.parse_args()
    folder = RESULTS / args.name
    folder.mkdir(parents=True, exist_ok=True)
    if not args.report:
        database = Database(ensure_database())
        for model_id in args.models or list(load_models()):
            run_model(model_id, folder, database)
    print("\n" + report(folder))


if __name__ == "__main__":
    main()
