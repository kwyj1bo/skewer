import glob
import os
import uuid

import psycopg
import pytest

BASE = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture
def dsn():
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
    yield url
    with psycopg.connect(BASE, autocommit=True) as c:
        c.execute(f"DROP DATABASE {name} WITH (FORCE)")


