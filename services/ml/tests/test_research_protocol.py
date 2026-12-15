from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from test_human_data import games

from skewer_ml.human_data import positions
from skewer_ml.research_metrics import CachedPolicy, paired_bootstrap
from skewer_ml.research_protocol import reserve


def test_reservation_excludes_spent_and_keeps_timestamp_ties():
    data = [replace(g, played_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=i))
            for i, g in enumerate(games(20))]
    spent = {data[-1].fingerprint}
    train, val, final = reserve(data, spent, 3, 3)
    assert not {g.fingerprint for g in final} & spent
    assert max(g.played_at for g in train) < min(g.played_at for g in val)
    assert max(g.played_at for g in val) < min(g.played_at for g in final)
    assert not {g.id for g in train + val} & {g.id for g in final}


def test_reservation_rejects_insufficient_fresh_games():
    with pytest.raises(ValueError, match="not enough fresh"):
        reserve(games(20), set())


def test_paired_intervals_compare_games_not_independent_moves():
    rows = positions(games(10))
    class Perfect:
        name = "perfect"
        def logits(self, rows):
            return [np.array([float(m == r.played) for m in r.board.legal_moves]) for r in rows]
    cached = CachedPolicy(Perfect(), rows)
    result = paired_bootstrap(cached, cached, rows)
    assert result["top1Delta95"] == [0.0, 0.0]
    assert result["nllDelta95"] == [0.0, 0.0]
