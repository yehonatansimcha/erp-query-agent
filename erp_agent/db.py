"""Read-only access to the database. All safety rules live here, in code, not in the prompt.

Layers, each of which works alone:
1. The file is opened with mode=ro, so SQLite itself refuses every write.
2. An authorizer callback allows only SELECT/READ/FUNCTION while a statement is compiled.
3. check_select() rejects anything that is not one SELECT, with a clear message.
4. A time limit, a row limit and a value-size limit stop runaway queries.
"""

import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

MAX_ROWS = 50
SAMPLE_ROWS = 3
TIMEOUT_SECONDS = 8.0
MAX_CELL_CHARS = 200
MAX_SAMPLE_CHARS = 40  # sample rows are re-sent in every request, so keep them short
MAX_SQL_CHARS = 5000

FORBIDDEN = (
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE",
    "ATTACH", "DETACH", "PRAGMA", "VACUUM", "REINDEX",
)  # fmt: skip
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}
# Text literals, quoted identifiers and comments: ignored when looking for keywords.
_QUOTED = re.compile(
    r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|`[^`]*`|\[[^\]]*\]|--[^\n]*|/\*.*?\*/", re.S
)


class QueryError(Exception):
    """A query was rejected or failed. The message is safe to return to the model."""


def check_select(sql: str) -> str:
    """Return the cleaned statement, or raise QueryError if it is not a single SELECT."""
    if not isinstance(sql, str) or not sql.strip():
        raise QueryError("The sql argument is empty.")
    if len(sql) > MAX_SQL_CHARS:
        raise QueryError(f"The query is longer than {MAX_SQL_CHARS} characters.")
    statement = sql.strip().rstrip(";").strip()
    bare = _QUOTED.sub(" ", statement)
    if ";" in bare:
        raise QueryError("Only one statement per call is allowed.")
    found = re.search(rf"\b({'|'.join(FORBIDDEN)})\b", bare, re.I)
    if found:
        raise QueryError(f"{found.group(1).upper()} is not allowed. The database is read-only.")
    if not re.match(r"\s*(SELECT|WITH)\b", bare, re.I):
        raise QueryError("Only SELECT queries are allowed. The database is read-only.")
    return statement


class Database:
    """A read-only view of one SQLite file. Every call opens and closes its own connection."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).resolve()

    def _connect(self, tables_read: set[str] | None = None) -> sqlite3.Connection:
        con = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True)
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        deadline = time.monotonic() + TIMEOUT_SECONDS
        con.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)

        def authorize(action: int, arg1: str | None, arg2: str | None, *_: object) -> int:
            if action not in _ALLOWED_ACTIONS:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() == "load_extension":
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ and arg1 and tables_read is not None:
                tables_read.add(arg1)
            return sqlite3.SQLITE_OK

        if tables_read is not None:
            con.set_authorizer(authorize)
        return con

    def table_names(self) -> list[str]:
        """Return the names of the real tables (no views, no SQLite internals)."""
        with closing(self._connect()) as con:
            rows = con.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        return [name for (name,) in rows]

    def describe(self, table: str) -> dict:
        """Return columns, types, keys, row count and sample rows of an existing table."""
        names = {name.lower(): name for name in self.table_names()}
        real = names.get(str(table).strip().strip('"[]`').lower())
        if real is None:
            raise QueryError(f"No table named {table!r}. Tables: {', '.join(names.values())}")
        quoted = '"' + real.replace('"', '""') + '"'  # real comes from the database, not the model
        with closing(self._connect()) as con:
            info = con.execute(f"PRAGMA table_info({quoted})").fetchall()
            keys = con.execute(f"PRAGMA foreign_key_list({quoted})").fetchall()
            count = con.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]  # noqa: S608
            sample = con.execute(f"SELECT * FROM {quoted} LIMIT {SAMPLE_ROWS}").fetchall()  # noqa: S608
        targets = {key[3]: f"{key[2]}.{key[4] or key[3]}" for key in keys}
        columns = []
        for _, name, kind, _, _, primary in info:
            column = {"name": name, "type": kind}
            if primary:
                column["primary_key"] = True
            if name in targets:
                column["references"] = targets[name]
            columns.append(column)
        return {
            "table": real,
            "row_count": count,
            "columns": columns,
            "sample_rows": [[_cell(value, MAX_SAMPLE_CHARS) for value in row] for row in sample],
        }

    def tables_used(self, sql: str) -> set[str]:
        """Return the tables a valid query reads, without running it."""
        used: set[str] = set()
        with closing(self._connect(used)) as con:
            try:
                con.execute(f"EXPLAIN {check_select(sql)}").fetchall()
            except (sqlite3.Error, sqlite3.Warning) as exc:
                raise QueryError(str(exc)) from exc
        real = set(self.table_names())
        return used & real

    def select(self, sql: str) -> dict:
        """Run one SELECT and return at most MAX_ROWS rows."""
        statement = check_select(sql)
        with closing(self._connect(set())) as con:
            try:
                cursor = con.execute(statement)
                rows = cursor.fetchmany(MAX_ROWS + 1)
            except (sqlite3.Error, sqlite3.Warning) as exc:
                message = str(exc)
                if message == "interrupted":
                    message = (
                        f"The query ran longer than {TIMEOUT_SECONDS:.0f} seconds. Simplify it."
                    )
                raise QueryError(message) from exc
            columns = [item[0] for item in cursor.description]
        kept = [[_cell(value) for value in row] for row in rows[:MAX_ROWS]]
        return {
            "columns": columns,
            "rows": kept,
            "row_count": len(kept),
            "truncated": len(rows) > MAX_ROWS,
        }


def _cell(value: object, limit: int = MAX_CELL_CHARS) -> object:
    """Make one value safe for JSON and short enough for the model's context."""
    if isinstance(value, bytes):
        return "<binary>"
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "…"
    return value
