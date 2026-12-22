"""The agent loop: plan -> act -> observe, until the model answers or the step limit is reached."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from erp_agent.db import Database
from erp_agent.grounding import ungrounded_numbers
from erp_agent.prompts import SYSTEM_PROMPT
from erp_agent.tools import TOOL_SCHEMAS, Toolbox

MAX_STEPS = 12
MAX_QUESTION_CHARS = 500
STATUSES = ("ANSWER", "CLARIFY", "NO_DATA", "REFUSED")
_TAG = re.compile(rf"\[\[\s*({'|'.join(STATUSES)})\s*\]\]")


class Model(Protocol):
    """What the loop needs from a model. ChatModel is the real one; tests use a script."""

    requests: int
    tokens: int

    def complete(self, messages: list[dict], tools: list[dict]) -> dict: ...


@dataclass
class Step:
    """One tool call, as shown to the user."""

    tool: str
    arguments: dict
    result: dict


@dataclass
class Turn:
    """One question and everything that happened until its answer."""

    question: str
    model_id: str = ""
    status: str = ""  # one of STATUSES, or STEP_LIMIT
    answer: str = ""
    steps: list[Step] = field(default_factory=list)
    ungrounded: list[str] = field(default_factory=list)
    messages: list[dict] = field(default_factory=list)
    requests: int = 0
    tokens: int = 0

    @property
    def final_query(self) -> Step | None:
        """Return the last query that succeeded: the one behind the answer."""
        done = [s for s in self.steps if s.tool == "run_select_query" and "error" not in s.result]
        return done[-1] if done else None


def run_agent(
    question: str,
    model: Model,
    database: Database,
    history: list[Turn] | None = None,
    model_id: str = "",
    on_step: Callable[[Step], None] | None = None,
) -> Turn:
    """Answer one question. Raises ValueError for bad input and ProviderError from the model."""
    question = question.strip()
    if not question or len(question) > MAX_QUESTION_CHARS:
        raise ValueError(f"The question must have 1-{MAX_QUESTION_CHARS} characters")
    turn = Turn(question, model_id, messages=[{"role": "user", "content": question}])
    past, sources, described = _replay(history or [], model_id)
    sources += [SYSTEM_PROMPT, question]
    toolbox = Toolbox(database)
    toolbox.described = described
    requests, tokens = model.requests, model.tokens
    corrected = False

    for _ in range(MAX_STEPS):
        prompt = [{"role": "system", "content": SYSTEM_PROMPT}, *past, *turn.messages]
        message = model.complete(prompt, TOOL_SCHEMAS)
        turn.messages.append(message)
        turn.requests, turn.tokens = model.requests - requests, model.tokens - tokens
        calls = message.get("tool_calls") or []
        for call in calls:
            name = call["function"]["name"]
            arguments, result = toolbox.call(name, call["function"]["arguments"])
            step = Step(name, arguments, result)
            turn.steps.append(step)
            sources += [arguments, result]
            content = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            turn.messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
            if on_step:
                on_step(step)
        if calls:
            continue

        turn.status, turn.answer = _parse(message.get("content") or "")
        turn.ungrounded = ungrounded_numbers(turn.answer, sources)
        problem = _problem(turn)
        if not problem or corrected:
            return turn
        corrected = True  # one chance to fix the reply; after that the app shows a warning
        turn.messages.append({"role": "user", "content": problem})

    turn.status, turn.answer = "STEP_LIMIT", ""
    return turn


def _parse(text: str) -> tuple[str, str]:
    """Split the status tag from the reply. A missing tag means ANSWER."""
    tag = _TAG.search(text)
    return (tag.group(1) if tag else "ANSWER"), _TAG.sub("", text).strip()


def _problem(turn: Turn) -> str:
    """Return a correction request if the reply fails a check in code, else ''."""
    if not turn.answer:
        return "Automatic check: the reply is empty. Answer in the required format."
    if turn.ungrounded:
        return (
            f"Automatic check: {', '.join(turn.ungrounded)} appear in no query result. Get them "
            "with a query or remove them, then send the full reply again in the required format."
        )
    return ""


def _replay(history: list[Turn], model_id: str) -> tuple[list[dict], list[object], set[str]]:
    """Return past messages, their data and the tables they inspected.

    The last turn is sent in full, so a follow-up question does not repeat the inspection.
    Older turns, and turns of another model, are sent as text only, to save tokens.
    """
    messages: list[dict] = []
    sources: list[object] = []
    described: set[str] = set()
    finished = [turn for turn in history if turn.answer][-4:]
    for turn in finished:
        sources += [turn.question, turn.answer]
        if turn is finished[-1] and turn.model_id == model_id:
            messages += turn.messages
            for step in turn.steps:
                sources += [step.arguments, step.result]
                if step.tool == "describe_table" and "error" not in step.result:
                    described.add(step.result["table"])
        else:
            messages.append({"role": "user", "content": turn.question})
            messages.append({"role": "assistant", "content": turn.answer})
    return messages, sources, described
