from datetime import UTC, datetime, timedelta

import chess
import pytest

from skewer_ml.human_data import HumanGame, chronological_split, deduplicate, positions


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
