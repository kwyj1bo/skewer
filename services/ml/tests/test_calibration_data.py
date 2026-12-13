import chess
import pytest

from skewer_ml.calibration_data import Sample, Sampler, _replay, game_bucket, phase_of


def test_bounded_deterministic_stratification_and_one_per_game_phase():
    sampler = Sampler()
    rows = []
    for game in range(1, 2000):
        for phase_index, phase in enumerate(("opening", "middlegame", "endgame")):
            for offset in range(5):
                board = chess.Board()
                board.turn = game % 2 == 0
                rows.append(Sample(game, phase_index * 10 + offset, board, next(iter(board.legal_moves)), phase))
    for row in rows:
        sampler.add(row)
    partitions = sampler.partitions()
    repeated = Sampler()
    for row in rows:
        repeated.add(row)
    for bucket, (partition, again) in enumerate(zip(partitions, repeated.partitions(), strict=True)):
        assert len(partition) == 128
        assert [(row.game_id, row.ply) for row in partition] == [(row.game_id, row.ply) for row in again]
        assert all(game_bucket(row.game_id) == bucket for row in partition)
        assert len({(row.game_id, row.phase) for row in partition}) == 128
        strata = {(color, phase): sum(row.board.turn == color and row.phase == phase for row in partition)
                  for color in chess.COLORS for phase in ("opening", "middlegame", "endgame")}
        assert max(strata.values()) - min(strata.values()) <= 1
    assert sum(len(group) for group in sampler.strata.values()) <= 12 * 128
    assert not {row.game_id for row in partitions[0]} & {row.game_id for row in partitions[1]}


def test_phase_rules_match_web_material_and_ply():
    board = chess.Board()
    assert phase_of(board, 20) == "opening"
    assert phase_of(board, 21) == "middlegame"
    board.remove_piece_at(chess.D1)
    board.remove_piece_at(chess.A8)
    assert phase_of(board, 1) == "middlegame"
    assert phase_of(chess.Board("8/5k2/8/8/8/8/3R4/4K3 w - - 0 60"), 1) == "endgame"


def test_replay_restores_repetitions_counters_and_black_turn():
    board = chess.Board()
    moves = ["Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1", "Ng8"]
    samples = []
    for ply, san in enumerate(moves, 1):
        move = board.parse_san(san)
        samples.append(Sample(1, ply, chess.Board(" ".join(board.fen().split()[:4])), move, "opening"))
        board.push(move)
    replayed = _replay(samples, {1: " ".join(moves)})
    assert len(replayed) == 8
    assert replayed[-1].board.turn == chess.BLACK
    assert replayed[-1].board.halfmove_clock == 7
    after = replayed[-1].board.copy()
    after.push(replayed[-1].played)
    assert after.is_repetition(3)
    wrong = Sample(1, 1, chess.Board(), chess.Move.from_uci("e2e4"), "opening")
    assert _replay([wrong], {1: "Nf3"}) == []
    assert _replay([wrong], {1: "invalid"}) == []


@pytest.mark.parametrize("limit", [0, 129])
def test_cannot_exceed_position_budget(limit):
    with pytest.raises(ValueError, match="limit"):
        Sampler(limit)
