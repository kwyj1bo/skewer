import shutil
from collections import OrderedDict

import chess
import chess.engine
import numpy as np
import pytest
from onnx import TensorProto, helper, numpy_helper

from skewer_ml.calibration_data import Sample
from skewer_ml.calibration_policy import CANDIDATE_NODES, ROOT_NODES, OnnxPolicy, Score, StockfishEvaluator
from skewer_ml.encoding import move_index


class Policy:
    def probabilities(self, board):
        return {move: (index + 1) / 1000 for index, move in enumerate(sorted(board.legal_moves, key=str))
                if move.promotion in (None, chess.QUEEN)}


class Evaluator(StockfishEvaluator):
    def __init__(self, root, checked, historical=None, probabilities=None):
        self.policy = Policy()
        if probabilities:
            self.policy.probabilities = lambda _: probabilities
        self.root, self.checked, self.historical = root, checked, historical
        self.calls = []

    def _search(self, board, nodes, moves, multipv):
        self.calls.append((nodes, moves, multipv))
        if moves is None:
            return self.root
        if len(moves) == 1 and self.historical is not None:
            return {moves[0]: self.historical}
        return {move: self.checked.get(move, Score(0)) for move in moves}


def test_candidate_union_overrides_root_and_never_adds_human_move():
    board = chess.Board()
    played = chess.Move.from_uci("a2a3")
    roots = {chess.Move.from_uci(uci): Score(cp) for uci, cp in (("e2e4", 900), ("d2d4", 10), ("b1c3", 0))}
    probabilities = Policy().probabilities(board)
    probabilities[chess.Move.from_uci("e2e4")] = 0.9
    evaluator = Evaluator(roots, {chess.Move.from_uci("e2e4"): Score(50)}, historical=Score(-150),
                          probabilities=probabilities)
    result = evaluator.evaluate(Sample(1, 1, board, played, "opening"))
    assert played not in result.moves
    assert result.human_loss == 200  # The restricted e4 score replaces the root's 900cp score.
    assert set(result.moves) == set(roots) | set(evaluator.calls[1][1])
    assert len(evaluator.calls[1][1]) == 8
    assert evaluator.calls[-1] == (CANDIDATE_NODES, [played], 1)
    assert result.losses[result.moves.index(chess.Move.from_uci("e2e4"))] == 0


def test_historical_better_than_candidates_does_not_change_pool_reference():
    board = chess.Board()
    evaluator = Evaluator({chess.Move.from_uci("e2e4"): Score(50)}, {}, historical=Score(900))
    result = evaluator.evaluate(Sample(1, 1, board, chess.Move.from_uci("a2a3"), "opening"))
    assert result.human_loss == 0
    assert max(result.losses) == 50


def test_mate_in_one_outside_network_pool_and_root_bypasses_penalty():
    board = chess.Board("7k/5Q2/6K1/8/8/8/8/8 w - - 0 1")
    legal = list(board.legal_moves)
    evaluator = Evaluator({legal[-1]: Score(200)}, {})
    result = evaluator.evaluate(Sample(1, 1, board, legal[-1], "endgame"))
    assert result.moves
    assert set(result.losses) == {0}
    for move in result.moves:
        after = board.copy()
        after.push(move)
        assert after.is_checkmate()


def test_shortest_verified_winning_mate_only():
    board = chess.Board()
    e4, d4, nf3 = map(chess.Move.from_uci, ("e2e4", "d2d4", "g1f3"))
    evaluator = Evaluator({e4: Score(1000, 5), d4: Score(1000, 3), nf3: Score(1000, 8)},
                          {e4: Score(1000, 5), d4: Score(1000, 3), nf3: Score(1000, 8)})
    result = evaluator.evaluate(Sample(1, 1, board, e4, "opening"))
    assert result.moves == (d4,)


def test_winning_position_filters_repetition_before_network_top8():
    board = chess.Board()
    for san in ["Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1"]:
        board.push_san(san)
    draw = chess.Move.from_uci("f6g8")
    win = chess.Move.from_uci("e7e5")
    probabilities = {draw: 1.0, **{move: 0.01 for move in board.legal_moves if move != draw}}
    evaluator = Evaluator({win: Score(300), draw: Score(200)}, {win: Score(300)},
                          probabilities=probabilities)
    result = evaluator.evaluate(Sample(1, 8, board, draw, "opening"))
    assert draw not in evaluator.calls[1][1]
    assert draw not in result.moves
    assert result.human_loss == 300
    assert len(evaluator.calls[1][1]) == 8


def test_engine_search_resets_history_sorts_root_moves_and_uses_black_pov():
    board = chess.Board()
    board.push_san("e4")
    board.push_san("e5")
    board.push_san("Nf3")
    moves = [chess.Move.from_uci("g8f6"), chess.Move.from_uci("b8c6")]

    class Engine:
        def __init__(self):
            self.games = []

        def analysis(self, searched, limit, *, multipv, root_moves, game):
            assert searched.turn == chess.BLACK
            assert not searched.move_stack and searched.halfmove_clock == 0 and searched.fullmove_number == 1
            assert limit.nodes in (ROOT_NODES, CANDIDATE_NODES) and limit.time is None
            assert root_moves == sorted(moves, key=str)
            self.games.append(game)
            return [{"pv": [move], "score": chess.engine.PovScore(chess.engine.Cp(-150), chess.WHITE),
                     "multipv": index + 1, "depth": 12} for index, move in enumerate(root_moves)]

    evaluator = object.__new__(StockfishEvaluator)
    evaluator.engine, evaluator.cache = Engine(), OrderedDict()
    scores = evaluator._search(board, CANDIDATE_NODES, moves, 2)
    assert all(score.cp == 150 for score in scores.values())
    assert evaluator._search(board, CANDIDATE_NODES, moves, 2) is scores
    assert len(evaluator.engine.games) == 1
    evaluator._search(board, ROOT_NODES, moves, 2)
    assert evaluator.engine.games[0] is not evaluator.engine.games[1]
    assert board.move_stack and board.fullmove_number == 2


def test_incomplete_search_is_an_error_and_cache_is_bounded():
    class Engine:
        incomplete = True

        def analysis(self, board, *args, **kwargs):
            if self.incomplete:
                return []
            return [{"pv": [chess.Move.from_uci("e2e4")], "score": chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE)}]

    evaluator = object.__new__(StockfishEvaluator)
    evaluator.engine, evaluator.cache = Engine(), OrderedDict()
    with pytest.raises(RuntimeError, match="no exact"):
        evaluator._search(chess.Board(), 1, [chess.Move.from_uci("e2e4")], 1)
    evaluator.engine.incomplete = False
    for nodes in range(300):
        evaluator._search(chess.Board(), nodes, [chess.Move.from_uci("e2e4")], 1)
    assert len(evaluator.cache) == 256


def constant_onnx():
    policy = np.full((1, 4096), -100.0, dtype=np.float32)
    policy[0, move_index(chess.Move.from_uci("e2e4"), chess.WHITE)] = 1
    policy[0, move_index(chess.Move.from_uci("d2d4"), chess.WHITE)] = 0
    node = helper.make_node("Constant", [], ["policy"], value=numpy_helper.from_array(policy))
    graph = helper.make_graph([node], "constant-policy",
                              [helper.make_tensor_value_info("planes", TensorProto.FLOAT, [1, 17, 8, 8])],
                              [helper.make_tensor_value_info("policy", TensorProto.FLOAT, [1, 4096])])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    return model.SerializeToString()


def test_real_onnx_legal_normalization_and_color_mirroring():
    policy = OnnxPolicy(constant_onnx())
    white, black = chess.Board(), chess.Board()
    black.turn = chess.BLACK
    for board, best, second in ((white, "e2e4", "d2d4"), (black, "e7e5", "d7d5")):
        probabilities = policy.probabilities(board)
        assert set(probabilities) == set(board.legal_moves)
        assert sum(probabilities.values()) == pytest.approx(1)
        assert probabilities[chess.Move.from_uci(best)] / probabilities[chess.Move.from_uci(second)] == pytest.approx(np.e)
        assert max(probabilities, key=probabilities.get) == chess.Move.from_uci(best)


@pytest.mark.skipif(not shutil.which("stockfish"), reason="Stockfish not installed")
def test_live_stockfish_bounded_smoke():
    evaluator = StockfishEvaluator(OnnxPolicy(constant_onnx()))
    try:
        result = evaluator.evaluate(Sample(1, 1, chess.Board(), chess.Move.from_uci("e2e4"), "opening"))
        assert 1 <= len(result.moves) <= 11
        assert all(0 <= loss <= 1000 for loss in result.losses)
        assert evaluator.settings["rootNodes"] == 60_000
        assert evaluator.settings["candidateNodes"] == 180_000
        assert evaluator.settings["threads"] == 1 and evaluator.settings["hashMb"] == 16
        assert "Stockfish" in evaluator.settings["name"]
    finally:
        evaluator.close()


def test_search_timeout_is_not_cached_or_treated_as_clean_bestmove():
    class Stalled:
        def analysis(self, *args, **kwargs):
            raise TimeoutError("search watchdog expired")

    evaluator = object.__new__(StockfishEvaluator)
    evaluator.engine, evaluator.cache = Stalled(), OrderedDict()
    with pytest.raises(TimeoutError, match="watchdog"):
        evaluator._search(chess.Board(), CANDIDATE_NODES, None, 3)
    assert not evaluator.cache


@pytest.mark.parametrize("mate,expected", [(1, 1000), (3, 1000), (8, 1000), (-1, -1000), (-8, -1000)])
def test_mate_cp_matches_go_clamp_without_subtracting_distance(mate, expected):
    class Engine:
        def analysis(self, *args, **kwargs):
            return [{"pv": [chess.Move.from_uci("e2e4")],
                     "score": chess.engine.PovScore(chess.engine.Mate(mate), chess.WHITE)}]

    evaluator = object.__new__(StockfishEvaluator)
    evaluator.engine, evaluator.cache = Engine(), OrderedDict()
    scores = evaluator._search(chess.Board(), CANDIDATE_NODES, None, 1)
    assert scores[chess.Move.from_uci("e2e4")].cp == expected
    assert scores[chess.Move.from_uci("e2e4")].mate == mate


def test_bound_lines_never_replace_latest_exact_score_and_mixed_depth_order():
    moves = list(map(chess.Move.from_uci, ("e2e4", "g1f3", "d2d4")))

    def info(slot, move, cp, depth, **extra):
        return {"multipv": slot, "pv": [move], "score": chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
                "depth": depth, **extra}

    class Engine:
        def analysis(self, *args, **kwargs):
            return [info(1, moves[0], 30, 12), info(2, moves[1], 20, 12), info(3, moves[2], 10, 12),
                    info(1, moves[0], 28, 13, lowerbound=True), info(2, moves[1], 90, 14, upperbound=True),
                    {"multipv": 1, "depth": 15, "nodes": 60_000}]

    evaluator = object.__new__(StockfishEvaluator)
    evaluator.engine, evaluator.cache = Engine(), OrderedDict()
    scores = evaluator._search(chess.Board(), ROOT_NODES, None, 3)
    assert list(scores) == moves and [score.cp for score in scores.values()] == [30, 20, 10]


def test_collect_mixed_depth_slots_deduplicates_like_go():
    from skewer_ml.calibration_policy import _collect

    e4, d4, nf3 = map(chess.Move.from_uci, ("e2e4", "d2d4", "g1f3"))
    slots = {1: {"depth": 13, "pv": [e4]}, 2: {"depth": 12, "pv": [e4]}, 3: {"depth": 13, "pv": [nf3]}}
    assert [line["pv"][0] for line in _collect(slots, 3)] == [e4, nf3]
    slots[2] = {"depth": 12, "pv": [d4]}
    assert [line["pv"][0] for line in _collect(slots, 3)] == [e4, nf3, d4]


def test_restricted_cp_cannot_erase_verified_root_mate():
    from skewer_ml.calibration_policy import _merge_scores

    e4, d4 = map(chess.Move.from_uci, ("e2e4", "d2d4"))
    assert _merge_scores({e4: Score(1000, 5)}, {e4: Score(715)})[e4] == Score(1000, 5)
    assert _merge_scores({e4: Score(1000, 5)}, {e4: Score(1000, 3)})[e4] == Score(1000, 3)
    assert _merge_scores({e4: Score(1000, 3)}, {e4: Score(1000, 5)})[e4] == Score(1000, 3)
    assert _merge_scores({d4: Score(300)}, {d4: Score(100)})[d4] == Score(100)
    evaluator = Evaluator({e4: Score(1000, 5)}, {e4: Score(715)})
    result = evaluator.evaluate(Sample(1, 1, chess.Board(), d4, "opening"))
    assert result.moves == (e4,)


def test_clean_mixed_depth_completion_keeps_only_returned_exact_candidates():
    e4, d4 = map(chess.Move.from_uci, ("e2e4", "d2d4"))

    class Engine:
        def analysis(self, *args, **kwargs):
            return [{"multipv": 1, "pv": [e4], "depth": 13,
                     "score": chess.engine.PovScore(chess.engine.Cp(30), chess.WHITE)},
                    {"multipv": 2, "pv": [e4], "depth": 12,
                     "score": chess.engine.PovScore(chess.engine.Cp(31), chess.WHITE)}]

    evaluator = object.__new__(StockfishEvaluator)
    evaluator.engine, evaluator.cache = Engine(), OrderedDict()
    scores = evaluator._search(chess.Board(), CANDIDATE_NODES, [e4, d4], 2)
    assert list(scores) == [e4] and scores[e4].cp == 30


def test_stream_has_total_wall_watchdog_and_discards_interrupted_lines(monkeypatch):
    import threading

    from skewer_ml import calibration_policy

    class Stalled:
        def __init__(self):
            self.closed = threading.Event()

        def analysis(self, *args, **kwargs):
            self.closed.wait(1)
            raise chess.engine.EngineTerminatedError("transport closed")

        def close(self):
            self.closed.set()

    monkeypatch.setattr(calibration_policy, "SEARCH_TIMEOUT", 0.01)
    evaluator = object.__new__(StockfishEvaluator)
    evaluator.engine, evaluator.cache = Stalled(), OrderedDict()
    with pytest.raises(TimeoutError, match="watchdog"):
        evaluator._search(chess.Board(), CANDIDATE_NODES, None, 3)
    assert evaluator.engine.closed.is_set() and not evaluator.cache
