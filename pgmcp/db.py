import psycopg
from psycopg import sql
from psycopg.rows import dict_row, tuple_row

DANGEROUS_ROLES = ["pg_read_server_files", "pg_write_server_files", "pg_execute_server_program", "pg_signal_backend", "pg_write_all_data"]


class UnsafeRole(Exception):
    pass


class Database:
    """A new connection for every call, so nothing set by one query can affect the next."""

    def __init__(self, url: str, timeout_ms: int = 5000, max_rows: int = 200, max_cell: int = 500):
        self.url, self.timeout_ms, self.max_rows, self.max_cell = url, timeout_ms, max_rows, max_cell

    def connect(self) -> psycopg.Connection:
        options = f"-c default_transaction_read_only=on -c statement_timeout={self.timeout_ms} -c lock_timeout=1000"
        conn = psycopg.connect(
            self.url, options=options, row_factory=dict_row, connect_timeout=10, application_name="postgres-readonly-mcp"
        )
        conn.read_only = True
        return conn

    def check_role(self) -> None:
        """The checks in guard.py can have holes. A role that cannot write anywhere has none."""
        with self.connect() as conn:
            r = conn.execute("SELECT current_user AS name, rolsuper, rolcreaterole FROM pg_roles WHERE rolname = current_user").fetchone()
            bad = [
                x["rolname"]
                for x in conn.execute(
                    "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s) AND pg_has_role(current_user, oid, 'MEMBER')", (DANGEROUS_ROLES,)
                )
            ]
            writable = conn.execute(
                "SELECT count(*) AS n FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace "
                "WHERE c.relkind IN ('r', 'p') AND s.nspname NOT LIKE 'pg\\_%' AND s.nspname <> 'information_schema' "
                "AND has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')"
            ).fetchone()["n"]
        if r["rolsuper"] or r["rolcreaterole"] or bad:
            raise UnsafeRole(f"{r['name']} has too many rights, use a separate role (see README)")
        if writable:
            raise UnsafeRole(f"{r['name']} can write to {writable} tables, use a role with SELECT only (see README)")

    def tables(self) -> list[dict]:
        with self.connect() as conn:
            return conn.execute("""
                SELECT s.nspname || '.' || c.relname AS table,
                       CASE c.relkind WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized view' ELSE 'table' END AS kind,
                       CASE WHEN c.reltuples < 0 THEN NULL ELSE c.reltuples::bigint END AS approx_rows,
                       obj_description(c.oid, 'pg_class') AS comment
                FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace
                WHERE c.relkind IN ('r', 'p', 'v', 'm') AND s.nspname NOT LIKE 'pg\\_%' AND s.nspname <> 'information_schema'
                  AND has_schema_privilege(s.oid, 'USAGE') AND has_any_column_privilege(c.oid, 'SELECT')
                ORDER BY 1""").fetchall()

    def describe(self, table: str) -> dict | None:
        schema, _, name = table.rpartition(".")
        with self.connect() as conn:
            t = conn.execute(
                "SELECT c.oid FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace "
                "WHERE s.nspname = %s AND c.relname = %s AND has_any_column_privilege(c.oid, 'SELECT')",
                (schema or "public", name),
            ).fetchone()
            if not t:
                return None
            columns = conn.execute(
                """
                SELECT a.attname AS name, format_type(a.atttypid, a.atttypmod) AS type, NOT a.attnotnull AS nullable,
                       col_description(a.attrelid, a.attnum) AS comment
                FROM pg_attribute a WHERE a.attrelid = %s AND a.attnum > 0 AND NOT a.attisdropped
                  AND has_column_privilege(a.attrelid, a.attnum, 'SELECT') ORDER BY a.attnum""",
                (t["oid"],),
            ).fetchall()
            keys = conn.execute(
                "SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conrelid = %s AND contype IN ('p', 'f', 'u') "
                "ORDER BY contype DESC",
                (t["oid"],),
            ).fetchall()
        return {"columns": columns, "keys": [k["d"] for k in keys]}

    def query(self, text: str) -> dict:
        with (
            self.connect() as conn,
            conn.cursor(name="mcp", row_factory=tuple_row) as cursor,
        ):  # a server-side cursor: extra rows never leave the server
            cursor.execute(sql.SQL(text))
            rows = cursor.fetchmany(self.max_rows + 1)
            columns = [c.name for c in cursor.description or []]
        cut = len(rows) > self.max_rows
        return {"columns": columns, "rows": [[self.cell(v) for v in r] for r in rows[: self.max_rows]], "truncated": cut}

    def cell(self, value):
        if value is None or isinstance(value, bool | int | float):
            return value
        text = f"<{len(value)} bytes>" if isinstance(value, bytes | memoryview) else str(value)
        return text if len(text) <= self.max_cell else text[: self.max_cell] + "…"
