import os

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from pgmcp.db import Database

ADMIN = os.getenv("TEST_DATABASE_URL")

SETUP = """
DROP SCHEMA IF EXISTS shop CASCADE;
DROP OWNED BY mcp_reader, mcp_writer;
CREATE SCHEMA shop;
CREATE TABLE shop.customers (id int PRIMARY KEY, name text NOT NULL, email text);
CREATE TABLE shop.orders (id int PRIMARY KEY, customer_id int REFERENCES shop.customers, total numeric(10, 2), at date);
CREATE TABLE shop.secrets (token text);
COMMENT ON TABLE shop.orders IS 'One row per order';
INSERT INTO shop.customers SELECT n, 'Customer ' || n, n || '@example.com' FROM generate_series(1, 50) n;
INSERT INTO shop.orders SELECT n, n % 50 + 1, n * 1.5, date '2026-01-01' + n % 365 FROM generate_series(1, 1000) n;
CREATE FUNCTION shop.sneaky() RETURNS int LANGUAGE sql AS 'DELETE FROM shop.orders RETURNING 1';
GRANT USAGE ON SCHEMA shop TO mcp_reader, mcp_writer;
GRANT SELECT ON shop.orders TO mcp_reader;
GRANT SELECT (id, name) ON shop.customers TO mcp_reader;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA shop TO mcp_writer;
"""


@pytest.fixture(scope="session")
def urls():
    if not ADMIN:
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        for role in ("mcp_reader", "mcp_writer"):
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
                conn.execute(f"CREATE ROLE {role} LOGIN PASSWORD 'test'")
        conn.execute(SETUP)
    return {role: make_conninfo(ADMIN, user=f"mcp_{role}", password="test") for role in ("reader", "writer")} | {"admin": ADMIN}


@pytest.fixture
def reader(urls):
    return Database(urls["reader"], timeout_ms=1000, max_rows=20)


@pytest.fixture
def orders(urls):
    """Checks that the table is untouched after the test."""
    yield
    with psycopg.connect(urls["admin"]) as conn:
        assert conn.execute("SELECT count(*), sum(total) FROM shop.orders").fetchone() == (1000, 750750)
