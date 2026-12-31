import asyncio
import json

import psycopg
import pytest
from mcp import Client

from pgmcp import server
from pgmcp.db import Database, UnsafeRole
from pgmcp.server import Audit, build


def test_only_readable_tables_and_columns(reader):
    assert [t["table"] for t in reader.tables()] == ["shop.customers", "shop.orders"]
    assert [c["name"] for c in reader.describe("shop.customers")["columns"]] == ["id", "name"]
    assert reader.describe("shop.orders")["keys"] == ["PRIMARY KEY (id)", "FOREIGN KEY (customer_id) REFERENCES shop.customers(id)"]
    assert reader.describe("shop.secrets") is None


def test_rows_are_limited(reader):
    r = reader.query("SELECT id, total FROM shop.orders ORDER BY id")
    assert (len(r["rows"]), r["truncated"], r["rows"][0]) == (20, True, [1, "1.50"])
    assert reader.query("SELECT 1 AS a, 2 AS a") == {"columns": ["a", "a"], "rows": [[1, 2]], "truncated": False}


def test_percent_signs_and_long_values(reader):
    assert reader.query("SELECT 7 % 4 AS m, 'a%s' LIKE 'a%' AS l")["rows"] == [[3, True]]
    assert len(reader.query("SELECT repeat('x', 100000)")["rows"][0][0]) == 501


# guard.py is skipped here on purpose: the database must hold on its own
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT shop.sneaky()",
        "WITH x AS (DELETE FROM shop.orders RETURNING *) SELECT * FROM x",
        "SELECT 1; DELETE FROM shop.orders",
        "SELECT 1; COMMIT; DELETE FROM shop.orders",
        "SELECT 1; SET TRANSACTION READ WRITE; DELETE FROM shop.orders",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT email FROM shop.customers",
        "SELECT * FROM shop.secrets",
    ],
)
def test_database_refuses_without_guard(reader, orders, sql):
    with pytest.raises(psycopg.Error):
        reader.query(sql)


def test_writing_role_still_cannot_write(urls, orders):
    db = Database(urls["writer"])
    for sql in ("SELECT shop.sneaky()", "WITH x AS (DELETE FROM shop.orders RETURNING *) SELECT * FROM x"):
        with pytest.raises(psycopg.Error):
            db.query(sql)


def test_slow_query_is_stopped(reader):
    with pytest.raises(psycopg.errors.QueryCanceled):
        reader.query("SELECT count(*) FROM generate_series(1, 100000000) a, generate_series(1, 1000) b")


def test_unsafe_roles_are_not_accepted(urls, reader):
    reader.check_role()
    for role in ("admin", "writer"):
        with pytest.raises(UnsafeRole):
            Database(urls[role]).check_role()


def test_through_the_protocol(reader, orders, tmp_path):
    log = tmp_path / "audit.jsonl"

    async def session():
        async with Client(build(reader, Audit(str(log)))) as client:
            tools = [t.name for t in (await client.list_tools()).tools]
            out = []
            for sql in ("SELECT count(*) AS n FROM shop.orders", "DELETE FROM shop.orders", "SELECT nope FROM shop.orders"):
                out.append((await client.call_tool("run_query", {"sql": sql})).content[0].text)
            return tools, out

    tools, (ok, refused, error) = asyncio.run(session())
    assert tools == ["list_tables", "describe_table", "run_query"]
    assert json.loads(ok)["rows"] == [[1000]]
    assert refused == "Error: only SELECT is allowed"
    assert "nope" in error
    assert [json.loads(x)["status"] for x in log.read_text().splitlines()] == ["ok", "refused", "error"]


def test_main_refuses_admin(monkeypatch, urls):
    monkeypatch.setenv("DATABASE_URL", urls["admin"])
    with pytest.raises(SystemExit, match="too many rights"):
        server.main()
