import pytest

from pgmcp.guard import Refused, check


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM shop.orders WHERE total > 10 ORDER BY at LIMIT 5",
        "WITH m AS (SELECT date_trunc('month', at) AS m, sum(total) AS s FROM shop.orders GROUP BY 1) SELECT * FROM m",
        "SELECT 1 UNION ALL SELECT 2;",
        "SELECT 'DROP TABLE x; DELETE FROM y' AS text",
        "SELECT pg_size_pretty(pg_total_relation_size('shop.orders'))",
        "SELECT updated_at, count(*) FILTER (WHERE total > 1), row_number() OVER (ORDER BY id) FROM t",
        "SELECT * FROM t -- delete",
    ],
)
def test_allowed(sql):
    check(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM shop.orders",
        "SELECT 1; DROP TABLE shop.orders",
        "WITH x AS (DELETE FROM shop.orders RETURNING *) SELECT * FROM x",
        "WITH x AS (INSERT INTO shop.orders VALUES (1) RETURNING *) SELECT * FROM x",
        "SELECT * INTO copy FROM shop.orders",
        "SELECT * FROM shop.orders FOR UPDATE",
        "EXPLAIN ANALYZE DELETE FROM shop.orders",
        "COPY shop.orders TO '/tmp/x'",
        "COPY (SELECT 1) TO PROGRAM 'id'",
        "SET default_transaction_read_only = off",
        "BEGIN; DELETE FROM shop.orders; COMMIT",
        "DO $$ BEGIN DELETE FROM shop.orders; END $$",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT PG_CATALOG.PG_READ_FILE('/etc/passwd')",
        "SELECT \"pg_read_file\"('/etc/passwd')",
        "SELECT * FROM pg_ls_dir('/')",
        "SELECT lo_import('/etc/passwd')",
        "SELECT pg_sleep(100)",
        "SELECT pg_terminate_backend(1)",
        "SELECT set_config('transaction_read_only', 'off', false)",
        "SELECT * FROM dblink('host=x', 'SELECT 1') AS t(a int)",
        "SELECT query_to_xml('DELETE FROM shop.orders', true, true, '')",
        "VACUUM",
        "",
        "SELEC 1",
    ],
)
def test_refused(sql):
    with pytest.raises(Refused):
        check(sql)
