"""Checks a query before it reaches the database. The database has its own locks, see db.py; this one gives clear errors."""

import sqlglot
from sqlglot import exp


class Refused(Exception):
    pass


WRITES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Command,
    exp.Copy,
    exp.Set,
    exp.Into,
    exp.Lock,
)

# Allowed in a read-only transaction, but they reach files, other sessions, other servers or run SQL passed as text
FUNCTIONS = {
    "set_config", "dblink", "query_to_xml", "query_to_xmlschema", "query_to_xml_and_xmlschema", "cursor_to_xml", "table_to_xml",
    "schema_to_xml", "database_to_xml", "nextval", "setval", "txid_current", "ts_stat", "currval", "lastval",
}  # fmt: skip
PREFIXES = ("pg_", "lo_", "dblink_", "binary_upgrade_")
HARMLESS = {
    "pg_typeof",
    "pg_size_pretty",
    "pg_total_relation_size",
    "pg_relation_size",
    "pg_table_size",
    "pg_get_viewdef",
    "pg_get_indexdef",
}


def check(sql: str) -> None:
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="postgres") if s]
    except sqlglot.errors.SqlglotError as e:
        raise Refused(f"cannot parse the query: {str(e).splitlines()[0]}") from None
    if len(statements) != 1:
        raise Refused("send exactly one statement")
    query = statements[0]
    if not isinstance(query, exp.Query):
        raise Refused("only SELECT is allowed")
    for node in query.walk():
        if isinstance(node, WRITES):
            raise Refused(f"{node.key.upper()} is not allowed")
        if isinstance(node, exp.Func):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower().strip('"')
            if name in FUNCTIONS or (name.startswith(PREFIXES) and name not in HARMLESS):
                raise Refused(f"function {name} is not allowed")
