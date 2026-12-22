"""The agent's three tools (guidelines p.14).

A tool is a deterministic function that returns a JSON-ready dict. On failure it returns
{"error": "..."} and never raises, so the model can read the error and correct itself.
"""

import json
import sqlite3

from erp_agent.db import MAX_ROWS, SAMPLE_ROWS, Database, QueryError


def _tool(name: str, description: str, properties: dict) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            },
        },
    }


TOOL_SCHEMAS = [
    _tool("list_tables", "List the names of all tables in the ERP database.", {}),
    _tool(
        "describe_table",
        f"Return a table's columns, types, keys, row count and {SAMPLE_ROWS} sample rows. "
        "Call it for every table before using that table in a query.",
        {"table": {"type": "string", "description": "Exact table name from list_tables"}},
    ),
    _tool(
        "run_select_query",
        f"Run one read-only SQLite SELECT. Returns up to {MAX_ROWS} rows, or an error to fix. "
        "'truncated': true means more rows exist.",
        {"sql": {"type": "string", "description": "A single SQLite SELECT statement"}},
    ),
]


class Toolbox:
    """Runs tool calls for one conversation and remembers which tables were inspected."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self.described: set[str] = set()

    def list_tables(self) -> dict:
        """Return the table names."""
        return {"tables": self.database.table_names()}

    def describe_table(self, table: str) -> dict:
        """Return the structure of one table and mark it as inspected."""
        result = self.database.describe(table)
        self.described.add(result["table"])
        return result

    def run_select_query(self, sql: str) -> dict:
        """Run a SELECT, but only over tables whose structure was already inspected."""
        used = self.database.tables_used(sql)
        if not used:
            raise QueryError("The query must read from at least one table.")
        missing = sorted(used - self.described)
        if missing:
            raise QueryError(f"Call describe_table first for: {', '.join(missing)}")
        return self.database.select(sql)

    def call(self, name: str, arguments: str) -> tuple[dict, dict]:
        """Run one tool call from the model. Return (parsed arguments, result)."""
        functions = {
            "list_tables": self.list_tables,
            "describe_table": self.describe_table,
            "run_select_query": self.run_select_query,
        }
        try:
            parsed = json.loads(arguments or "{}")
        except (TypeError, json.JSONDecodeError):
            return {"raw": str(arguments)}, {"error": "The arguments are not valid JSON."}
        if parsed is None:
            parsed = {}
        if not isinstance(parsed, dict):
            return {"raw": parsed}, {"error": "The arguments must be a JSON object."}
        if name not in functions:
            return parsed, {"error": f"Unknown tool {name!r}. Tools: {', '.join(functions)}"}
        schema = next(t["function"] for t in TOOL_SCHEMAS if t["function"]["name"] == name)
        expected = set(schema["parameters"]["properties"])
        if set(parsed) != expected or not all(isinstance(v, str) for v in parsed.values()):
            wanted = ", ".join(sorted(expected)) or "no arguments"
            return parsed, {"error": f"{name} takes: {wanted} (text)."}
        try:
            return parsed, functions[name](**parsed)
        except (QueryError, sqlite3.Error) as exc:
            return parsed, {"error": str(exc)}
