"""Guarded text-to-SQL over one player's games.

The model writes a SELECT against three views that only contain the scouted
player's data:

  my_games(id, played_at, time_class, rated, color, my_rating, opponent_rating,
           result, eco, opening, plies, termination)
      color: 'white' | 'black'; result: 'win' | 'draw' | 'loss' (for the player)
  my_moves(game_id, ply, move_number, color, san, phase, clock_secs)
  my_mistakes(game_id, ply, judgement, win_drop, played_uci, best_uci, phase, clock_secs)
      judgement: 'inaccuracy' | 'mistake' | 'blunder'; win_drop: 0..1 winning chances lost

Defence in depth, each layer enough on its own for the common attacks:
  1. sqlglot parses the query: one SELECT, only those three tables, no
     dangerous functions, no locking clauses.
  2. The views are CTEs bound to the player id, so other players' data is
     not reachable from the query text.
  3. It runs in a READ ONLY transaction, under SET LOCAL ROLE skewer_readonly
     (SELECT on four tables only), with a 2 s statement timeout.
  4. At most 200 rows come back.
"""

from __future__ import annotations

import datetime as dt
import decimal

import psycopg
import sqlglot
from sqlglot import exp

ALLOWED_TABLES = {"my_games", "my_moves", "my_mistakes"}
BLOCKED_FUNCS = {
    "pg_sleep", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file", "lo_import", "lo_export", "lo_get",
    "dblink", "dblink_exec", "set_config", "current_setting", "pg_terminate_backend", "pg_cancel_backend", "query_to_xml",
    "pg_advisory_lock", "pg_notify", "txid_current", "nextval", "setval", "currval", "version",
}
MAX_ROWS = 200
TIMEOUT_MS = 2000

SCHEMA_DOC = __doc__.split("The model writes a SELECT against three views that only contain the scouted\nplayer's data:")[1].split("Defence")[0]

VIEWS = """
WITH my_games AS (
    SELECT g.id, g.played_at, g.time_class, g.rated,
           CASE WHEN g.white_id = %(pid)s THEN 'white' ELSE 'black' END AS color,
           CASE WHEN g.white_id = %(pid)s THEN g.white_rating ELSE g.black_rating END AS my_rating,
           CASE WHEN g.white_id = %(pid)s THEN g.black_rating ELSE g.white_rating END AS opponent_rating,
           CASE WHEN g.result = '1/2-1/2' THEN 'draw'
                WHEN (g.result = '1-0') = (g.white_id = %(pid)s) THEN 'win' ELSE 'loss' END AS result,
           g.eco, g.opening, g.plies, g.termination
    FROM games g WHERE g.white_id = %(pid)s OR g.black_id = %(pid)s
), my_moves AS (
    SELECT m.game_id, m.ply, (m.ply + 1) / 2 AS move_number, CASE WHEN m.white_moved THEN 'white' ELSE 'black' END AS color,
           m.move_san AS san, m.phase, m.clock_cs / 100 AS clock_secs
    FROM game_moves m WHERE m.mover_id = %(pid)s
), my_mistakes AS (
    SELECT k.game_id, k.ply, k.judgement, k.win_drop, k.played_uci, k.best_uci, k.phase, k.clock_cs / 100 AS clock_secs
    FROM mistakes k WHERE k.mover_id = %(pid)s
)
SELECT * FROM (
{query}
) AS q LIMIT {limit}
"""


class SQLRejected(ValueError):
    """The query is not allowed; the message says why, for the model to fix it."""


def check(query: str) -> str:
    """Validates the model's SQL and returns it normalised for Postgres."""
    q = query.strip().rstrip(";").strip()
    if not q:
        raise SQLRejected("empty query")
    try:
        stmts = sqlglot.parse(q, read="postgres")
    except sqlglot.errors.ParseError as e:
        raise SQLRejected(f"could not parse the SQL: {str(e).splitlines()[0]}") from e
    if len(stmts) != 1 or stmts[0] is None:
        raise SQLRejected("send exactly one statement")
    tree = stmts[0]
    if not isinstance(tree, exp.Query):
        raise SQLRejected("only SELECT queries are allowed")
    for node in tree.walk():
        if isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Alter, exp.Command,
                             exp.Merge, exp.TruncateTable, exp.Into, exp.Lock)):
            raise SQLRejected("only SELECT queries are allowed")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for t in tree.find_all(exp.Table):
        name = t.name.lower()
        if t.args.get("db") or t.args.get("catalog"):
            raise SQLRejected("schema-qualified names are not allowed")
        if name not in ALLOWED_TABLES and name not in ctes:
            raise SQLRejected(f"unknown table {t.name}; use my_games, my_moves or my_mistakes")
    for f in tree.find_all(exp.Func):
        fname = (f.sql_name() if not isinstance(f, exp.Anonymous) else f.name).lower()
        if fname in BLOCKED_FUNCS or fname.startswith(("pg_", "lo_", "dblink")):
            raise SQLRejected(f"function {fname} is not allowed")
    return tree.sql(dialect="postgres")


def _jsonable(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return float(v)
    return v


def run(conn: psycopg.Connection, player_id: int, query: str) -> dict:
    # psycopg treats % as a placeholder marker; the model's LIKE patterns need it escaped.
    sql = VIEWS.format(query=check(query).replace("%", "%%"), limit=MAX_ROWS)
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute(f"SET LOCAL statement_timeout = {TIMEOUT_MS}")
            conn.execute("SET LOCAL ROLE skewer_readonly")
            cur = conn.execute(sql, {"pid": player_id})
            cols = [d.name for d in cur.description] if cur.description else []
            rows = [[_jsonable(v) for v in r] for r in cur.fetchall()]
    except psycopg.errors.QueryCanceled as e:
        raise SQLRejected("the query took longer than 2 seconds; simplify it") from e
    except psycopg.Error as e:
        msg = (e.diag.message_primary if e.diag else None) or type(e).__name__
        raise SQLRejected(f"the database rejected the query: {msg}") from e
    return {"columns": cols, "rows": rows, "rowCount": len(rows), "truncated": len(rows) == MAX_ROWS}
