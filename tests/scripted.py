"""A scripted stand-in for a model: it replays fixed replies. The tools run for real."""

import json


def call(name: str, **arguments: str) -> dict:
    """Build an assistant message that requests one tool call."""
    function = {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}
    return {
        "role": "assistant",
        "tool_calls": [{"id": f"c-{name}", "type": "function", "function": function}],
    }


def say(text: str) -> dict:
    """Build a final assistant message."""
    return {"role": "assistant", "content": text}


def solve(sql: str, tables: list[str], reply: str) -> list[dict]:
    """Build the full script: list, describe, query, answer."""
    described = [call("describe_table", table=table) for table in tables]
    return [call("list_tables"), *described, call("run_select_query", sql=sql), say(reply)]


class ScriptedModel:
    """Returns the given messages in order and records what it was sent."""

    def __init__(self, replies: list[dict]) -> None:
        self.replies = list(replies)
        self.requests = 0
        self.tokens = 0
        self.seen: list[list[dict]] = []

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        self.requests += 1
        self.seen.append(list(messages))
        return self.replies.pop(0)
