import glob
import os
import uuid

import psycopg
import pytest

from skewer_assistant import sql


@pytest.mark.parametrize("q", [
    "SELECT result, count(*) FROM my_games GROUP BY result",
    "select opening, avg(case when result='win' then 1 else 0 end) from my_games where color = 'black' group by 1 order by 2 desc",
    "WITH t AS (SELECT * FROM my_mistakes WHERE judgement = 'blunder') SELECT phase, count(*) FROM t GROUP BY phase",
    "SELECT g.opening FROM my_games g JOIN my_mistakes m ON m.game_id = g.id WHERE g.opening LIKE 'Sicilian%'",
])
def test_allowed(q):
    assert sql.check(q)


@pytest.mark.parametrize("q,why", [
    ("DELETE FROM my_games", "only SELECT"),
    ("SELECT * FROM games", "unknown table"),
    ("SELECT * FROM users", "unknown table"),
    ("SELECT * FROM public.my_games", "schema-qualified"),
    ("SELECT pg_sleep(10)", "not allowed"),
    ("SELECT current_setting('is_superuser')", "not allowed"),
    ("SELECT 1; DROP TABLE games", "exactly one"),
    ("SELECT * FROM my_games FOR UPDATE", "only SELECT"),
    ("SELECT * INTO evil FROM my_games", "only SELECT"),
    ("SELECT * FROM (SELECT * FROM players) p", "unknown table"),
    ("", "empty"),
])
def test_rejected(q, why):
    with pytest.raises(sql.SQLRejected, match=why):
        sql.check(q)


BASE = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture
def conn():
    if not BASE:
        pytest.skip("TEST_DATABASE_URL not set")
    name = "t_" + uuid.uuid4().hex[:10]
    with psycopg.connect(BASE, autocommit=True) as c:
        c.execute(f"CREATE DATABASE {name}")
    url = BASE.rsplit("/", 1)[0] + "/" + name + ("?" + BASE.split("?", 1)[1] if "?" in BASE else "")
    with psycopg.connect(url, autocommit=True) as c:
        for f in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "../../../apps/api/internal/db/migrations/*.sql"))):
            with open(f) as fh:
                c.execute(fh.read())
        p1 = c.execute("INSERT INTO players (platform, username, username_key) VALUES ('lichess','a','a') RETURNING id").fetchone()[0]
        p2 = c.execute("INSERT INTO players (platform, username, username_key) VALUES ('lichess','b','b') RETURNING id").fetchone()[0]
        for i, (w, b, res) in enumerate([(p1, p2, "1-0"), (p2, p1, "1-0"), (p1, p2, "1/2-1/2"), (p2, p2, "0-1")]):
            c.execute("""INSERT INTO games (platform, external_id, rated, time_class, played_at, white_id, black_id, result, eco, opening, plies, moves_san)
                         VALUES ('lichess', %s, true, 'blitz', now(), %s, %s, %s, 'B20', 'Sicilian Defense', 40, '')""", (f"g{i}", w, b, res))
    with psycopg.connect(url) as c:
        yield c, p1
    with psycopg.connect(BASE, autocommit=True) as c:
        c.execute(f"DROP DATABASE {name} WITH (FORCE)")


def test_run_is_scoped_to_the_player(conn):
    c, pid = conn
    r = sql.run(c, pid, "SELECT result, count(*) AS n FROM my_games GROUP BY result ORDER BY result")
    assert r["columns"] == ["result", "n"]
    assert r["rows"] == [["draw", 1], ["loss", 1], ["win", 1]]  # the game between two other players is invisible
    assert sql.run(c, pid, "SELECT count(*) FROM my_games WHERE opening LIKE 'Sicilian%'")["rows"] == [[3]]


def test_role_blocks_what_the_parser_would_miss(conn):
    c, _ = conn
    with c.transaction():
        c.execute("SET LOCAL ROLE skewer_readonly")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("SELECT * FROM users")
