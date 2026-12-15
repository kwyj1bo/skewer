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


def partition_data():
    data = [replace(g, played_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=i))
            for i, g in enumerate(games(20))]
    return data, {"train": data[:3], "validation": data[3:5], "final": data[5:7]}


def test_global_guard_rejects_final_game_in_another_cohorts_development():
    from skewer_ml.research_protocol import validate_partitions

    data, first = partition_data()
    second = {"train": [replace(data[5], played_at=data[0].played_at)],
              "validation": data[8:10], "final": data[10:12]}
    with pytest.raises(ValueError, match="overlaps study training or validation"):
        validate_partitions({"first": first, "second": second})


def test_global_guard_rejects_duplicate_final_games():
    from skewer_ml.research_protocol import validate_partitions

    data, first = partition_data()
    second = {"train": data[7:9], "validation": data[9:11],
              "final": [replace(data[5], played_at=data[12].played_at)]}
    with pytest.raises(ValueError, match="duplicate final game"):
        validate_partitions({"first": first, "second": second})


def test_global_guard_reports_unique_final_game_count():
    from skewer_ml.research_protocol import validate_partitions

    _, partitions = partition_data()
    assert validate_partitions({"first": partitions}) == {
        "finalUniqueGames": 2, "crossCohortFinalDevelopmentConflicts": 0, "duplicateFinalGames": 0}


def test_prepare_validates_all_cohorts_before_writing(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    import skewer_ml.research_protocol as protocol

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(protocol, "COHORTS", [(1, "blitz"), (2, "rapid")])
    monkeypatch.setattr(protocol.psycopg, "connect", lambda dsn: nullcontext(SimpleNamespace(execute=lambda sql: None)))
    monkeypatch.setattr(protocol, "load_games", lambda conn, player, time_class: player)
    _, partitions = partition_data()

    def reservation(player, spent):
        if player == 2:
            raise ValueError("second cohort insufficient")
        return tuple(partitions.values())

    monkeypatch.setattr(protocol, "reserve", reservation)
    writes = []
    monkeypatch.setattr(protocol, "save_snapshot", lambda *args: writes.append(args))
    folder = tmp_path / "study"
    with pytest.raises(ValueError, match="second cohort"):
        protocol.prepare(folder)
    assert writes == []
    assert not folder.exists()


def test_prepare_records_retrospective_scope_and_publishes_complete_folder(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    import skewer_ml.research_protocol as protocol
    from skewer_ml.human_archive import save_snapshot

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(protocol, "COHORTS", [(1, "blitz")])
    monkeypatch.setattr(protocol.psycopg, "connect", lambda dsn: nullcontext(SimpleNamespace(execute=lambda sql: None)))
    monkeypatch.setattr(protocol, "load_games", lambda *args: [])
    data, partitions = partition_data()
    save_snapshot(tmp_path / "runs/maia3/datasets/1-blitz-100.json", [data[0]])
    monkeypatch.setattr(protocol, "reserve", lambda *args: tuple(partitions.values()))
    folder = tmp_path / "study"
    result = protocol.prepare(folder)
    assert (folder / "protocol.json").exists()
    assert all((folder / "1-blitz" / f"{key}.json").exists() for key in partitions)
    assert result["cohorts"][0]["evaluationType"] == "retrospective_returning_player"
    assert "validation" in result["developmentReuse"]
    assert "predate" in result["evaluation"]
