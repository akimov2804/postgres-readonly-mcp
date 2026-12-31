# postgres-readonly-mcp

[На русском](README.ru.md)

An MCP server that lets a language model explore a PostgreSQL database and run `SELECT`s, and nothing else. A model can be talked into anything, for example by a text stored in a table, so the server does not rely on it behaving.

## Three locks

1. **The role.** On start the server checks its own rights and refuses to run as a superuser or as a role that can write to any table.
2. **The session.** Each query gets a new read-only connection with a time limit and a server-side cursor, so a second statement or a very large result never gets through.
3. **The query.** It is parsed with sqlglot: one `SELECT`, no `FOR UPDATE`, no `DELETE` hidden in a `WITH`, no functions that read files, sleep, kill sessions or run SQL from a string.

The third lock is there mostly for clear errors, parsers have holes. The tests switch it off and check that the database refuses on its own.

## Setup

Create a role that can only read what you choose:

```sql
CREATE ROLE mcp_reader LOGIN PASSWORD '...';
GRANT USAGE ON SCHEMA shop TO mcp_reader;
GRANT SELECT ON shop.orders TO mcp_reader;
GRANT SELECT (id, name) ON shop.customers TO mcp_reader;  -- the email column stays hidden
```

```bash
pip install -r requirements.txt
```

Then add the server to your MCP client:

```json
{
  "mcpServers": {
    "postgres": {
      "command": "python",
      "args": ["-m", "pgmcp"],
      "env": {
        "PYTHONPATH": "/path/to/postgres-readonly-mcp",
        "DATABASE_URL": "postgresql://mcp_reader:...@localhost:5432/mydb"
      }
    }
  }
}
```

| Variable | Default | |
|---|---|---|
| `DATABASE_URL` | | required |
| `MAX_ROWS` | 200 | rows per query, the model is told if there were more |
| `TIMEOUT_MS` | 5000 | time limit per query |
| `AUDIT_LOG` | stderr | file for the query log, one JSON line per query, without results |

## Tools

- `list_tables`: tables and views the role can read, with approximate sizes and comments.
- `describe_table`: columns, types, comments and keys. Columns the role cannot read are not shown.
- `run_query`: one `SELECT`. Errors go back to the model as text so it can fix the query.

## Limitations

- Whatever the role can read may end up with the model provider. Grant access by column.
- A heavy query can still load the database until the time limit. Point the server at a replica if you have one.
- The query log contains the SQL, and values may appear in its conditions.
- Your own `SECURITY DEFINER` functions run with their owner's rights. Writes are still blocked, but they may read more than the role can.

## Tests

They need a real PostgreSQL and a superuser: the tests create the `shop` schema and two roles.

```bash
pip install -r requirements-dev.txt
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres pytest
```
