import json

from skewer_ml.fixture import build


def test_fixture_is_current():
    """If this fails, run `uv run python -m skewer_ml.fixture` and update encoding.ts to match."""
    with open("tests/fixtures/encoding.json") as f:
        assert json.load(f) == json.loads(json.dumps(build()))
