import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import chess
import pytest

from skewer_ml.human_archive import load_snapshot, save_snapshot
from skewer_ml.human_data import (
    HumanGame,
    chronological_split,
    deduplicate,
    manifest,
    positions,
    time_control_seconds,
)


def games(count=20):
    # Distinct, legal complete sequences, including transpositions between games.
    result = []
    for i in range(count):
        board = chess.Board()
        moves = []
        for ply in range(8):
            legal = list(board.legal_moves)
            move = legal[(i // (len(legal) ** (ply // 2)) + ply) % len(legal)]
            moves.append(move.uci())
            board.push(move)
        result.append(HumanGame(i, datetime(2025, 1, 1, tzinfo=UTC) + timedelta(days=i), tuple(moves),
                                chess.WHITE, 1500, 1600, "blitz", "180+2"))
    return result


def test_chronological_game_split_and_duplicate_removal():
    data = games()
    data.append(data[0])
    train, validation, test = chronological_split(data)
    assert len(train) + len(validation) + len(test) == len(deduplicate(data)) == 20
    assert max(g.played_at for g in train) < min(g.played_at for g in validation)
    assert max(g.played_at for g in validation) < min(g.played_at for g in test)
    assert not {g.id for g in train} & {g.id for g in validation + test}


def test_training_rows_keep_real_history_and_only_target_side():
    data = games(1)
    rows = positions(data)
    assert len(rows) == 4
    assert all(row.board.turn == chess.WHITE for row in rows)
    assert all(row.board.ply() == row.ply - 1 for row in rows)
    assert all(row.played in row.board.legal_moves for row in rows)


def test_malformed_game_does_not_leave_partial_training_rows():
    game = games(1)[0]
    bad = HumanGame(game.id, game.played_at, ("e2e4", "a1a8"), chess.WHITE, 1500, 1500, "blitz", "180")
    assert positions([bad]) == []


def test_tiny_datasets_are_not_presented_as_valid_holdouts():
    with pytest.raises(ValueError, match="at least 10"):
        chronological_split(games(5))


def test_pre_move_clock_does_not_use_current_or_future_post_move_clock():
    original = replace(games(1)[0], clocks=(17_900, 17_800, 17_700, 17_600, 17_500, 17_400, 17_300, 17_200))
    rows = positions([original])
    assert [row.pre_move_clock_cs for row in rows] == [18_000, 17_900, 17_700, 17_500]
    changed = positions([replace(original, clocks=(17_900, 17_800, 1, 2, 3, 4, 5, 6))])
    assert changed[1].pre_move_clock_cs == rows[1].pre_move_clock_cs
    assert changed[1].clock_cs == 1
    assert rows[0].time_class == original.time_class
    assert rows[0].time_control == original.time_control
    assert rows[0].played_at == original.played_at


def test_black_pre_move_clock_and_missing_clock_are_explicit():
    game = replace(games(1)[0], color=chess.BLACK, clocks=(1, 17_800, 2, None, 3, -1, 4, 17_000))
    assert [row.pre_move_clock_cs for row in positions([game])] == [18_000, 17_800, None, None]
    unsupported = replace(game, time_control="40/7200:3600")
    assert positions([unsupported])[0].pre_move_clock_cs is None
    assert positions([unsupported])[1].pre_move_clock_cs == 17_800


@pytest.mark.parametrize("field,value", [
    ("self_elo", 1800), ("opponent_elo", 1900), ("color", chess.BLACK),
    ("time_class", "rapid"), ("time_control", "600+5"), ("clocks", (123,)), ("result", "1-0"),
])
def test_manifest_changes_when_consumed_metadata_changes(field, value):
    game = games(1)[0]
    assert manifest([game])["sha256"] != manifest([replace(game, **{field: value})])["sha256"]


def test_chronological_boundaries_never_separate_equal_timestamps():
    data = games()
    data[14] = replace(data[14], played_at=data[13].played_at)
    data[17] = replace(data[17], played_at=data[16].played_at)
    train, validation, test = chronological_split(data)
    assert max(g.played_at for g in train) < min(g.played_at for g in validation)
    assert max(g.played_at for g in validation) < min(g.played_at for g in test)


def test_archive_reads_older_snapshots_without_optional_clocks_and_result(tmp_path):
    path = tmp_path / "snapshot.json"
    original = games(1)
    save_snapshot(path, original)
    saved = json.loads(path.read_text())
    del saved[0]["clocks"]
    del saved[0]["result"]
    path.write_text(json.dumps(saved))
    restored = load_snapshot(path)
    assert restored[0].moves == original[0].moves
    assert restored[0].clocks == ()
    assert restored[0].result == "1/2-1/2"


@pytest.mark.parametrize("control,expected", [
    ("180+2", (180.0, 2.0)), ("600", (600.0, 0.0)), ("60+0.5", (60.0, 0.5)),
    ("1/86400", None), ("-", None), ("40/7200:3600", None), ("", None),
])
def test_supported_time_controls_are_explicit(control, expected):
    assert time_control_seconds(control) == expected


def test_snapshot_roundtrip_preserves_metadata_and_manifest(tmp_path):
    original = [replace(games(1)[0], clocks=(None, 17_200), result="0-1")]
    path = tmp_path / "games.json"
    save_snapshot(path, original)
    restored = load_snapshot(path)
    assert restored == original
    assert manifest(restored) == manifest(original)
