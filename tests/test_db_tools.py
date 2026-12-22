"""The database is read-only and the tools behave as described in the guidelines."""

import json
import shutil
import sqlite3
import time

import pytest

from data.download import SHA256, sha256_of
from erp_agent import db as db_module
from erp_agent.db import Database, QueryError, check_select
from erp_agent.tools import TOOL_SCHEMAS, Toolbox

WRITES = [
    "INSERT INTO Orders (OrderID) VALUES (1)",
    "UPDATE Products SET UnitPrice = 0",
    "DELETE FROM Orders",
    "DROP TABLE Orders",
    "delete from Orders",
    "/* SELECT */ DELETE FROM Orders",
    "WITH old AS (SELECT 1) DELETE FROM Orders",
    "SELECT 1; DROP TABLE Orders",
    "CREATE TABLE x (a)",
    "ALTER TABLE Orders ADD COLUMN x",
    "REPLACE INTO Shippers VALUES (1, 'x', 'y')",
    "PRAGMA writable_schema = 1",
    "ATTACH DATABASE '/tmp/x.db' AS x",
    "VACUUM",
]


@pytest.mark.parametrize("sql", WRITES)
def test_write_is_rejected_by_code(database, sql):
    with pytest.raises(QueryError):
        database.select(sql)


@pytest.mark.parametrize("sql", WRITES)
def test_write_is_rejected_even_if_the_text_check_is_bypassed(tmp_path, database, monkeypatch, sql):
    copy = tmp_path / "copy.db"
    shutil.copy(database.path, copy)
    monkeypatch.setattr(db_module, "check_select", lambda text: text)
    with pytest.raises(QueryError):
        Database(copy).select(sql)
    assert sha256_of(copy) == SHA256


def test_connection_itself_is_read_only(database):
    con = database._connect()
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        con.execute("DELETE FROM Shippers")
    con.close()


def test_forbidden_word_inside_text_is_fine():
    assert check_select("SELECT 'DELETE; DROP' AS x;") == "SELECT 'DELETE; DROP' AS x"
    assert check_select('SELECT "update" FROM t')
    assert check_select("SELECT replace('a', 'b', 'c')")


def test_long_query_is_stopped(database, monkeypatch):
    monkeypatch.setattr(db_module, "TIMEOUT_SECONDS", 0.3)
    start = time.monotonic()
    with pytest.raises(QueryError, match="longer than"):
        database.select(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT MAX(i) FROM n"
        )
    assert time.monotonic() - start < 5


def test_row_limit(database):
    result = database.select("SELECT OrderID FROM Orders")
    assert (result["row_count"], len(result["rows"]), result["truncated"]) == (50, 50, True)
    exact = database.select("SELECT OrderID FROM Orders LIMIT 50")
    assert exact["truncated"] is False


def test_binary_columns_are_json_safe(database):
    assert "<binary>" in json.dumps(database.select("SELECT Picture FROM Categories LIMIT 1"))


@pytest.fixture
def toolbox(database):
    return Toolbox(database)


def test_there_are_two_to_four_tools():
    assert 2 <= len(TOOL_SCHEMAS) <= 4


def test_list_tables(toolbox):
    _, result = toolbox.call("list_tables", "{}")
    assert {"Orders", "Order Details", "Customers", "Products"} <= set(result["tables"])


def test_describe_table(toolbox):
    _, result = toolbox.call("describe_table", '{"table": "order details"}')
    assert result["table"] == "Order Details"
    assert len(result["sample_rows"]) == 3
    assert {"name": "OrderID", "type": "INTEGER"}.items() <= result["columns"][0].items()


def test_query_needs_inspected_tables(toolbox):
    call = '{"sql": "SELECT COUNT(*) FROM Orders"}'
    _, blocked = toolbox.call("run_select_query", call)
    assert "describe_table first for: Orders" in blocked["error"]
    toolbox.call("describe_table", '{"table": "Orders"}')
    _, result = toolbox.call("run_select_query", call)
    assert result["rows"] == [[16282]]


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("run_select_query", "{not json"),
        ("run_select_query", "[1]"),
        ("run_select_query", "{}"),
        ("run_select_query", '{"sql": 5}'),
        ("run_select_query", '{"sql": "SELECT 42"}'),
        ("run_select_query", '{"sql": "SELECT nope FROM Orders"}'),
        ("run_select_query", '{"sql": "SELECT * FROM inventory"}'),
        ("describe_table", '{"table": "Orders; DROP TABLE Orders"}'),
        ("delete_order", '{"id": 1}'),
    ],
)
def test_bad_calls_return_an_error_and_do_not_raise(toolbox, name, arguments):
    _, result = toolbox.call(name, arguments)
    assert list(result) == ["error"]
