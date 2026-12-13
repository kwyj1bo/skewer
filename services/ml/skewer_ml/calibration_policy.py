"""Exported ONNX preferences and bounded Stockfish quality-v1 candidate evaluation."""

from __future__ import annotations

import math
import os
import shutil
import threading
from collections import OrderedDict
from dataclasses import dataclass

import chess
import chess.engine
import numpy as np
import onnxruntime as ort

from .calibration_data import Sample
from .calibration_quality import loss_cp
from .encoding import encode_planes, move_index

ROOT_NODES = 60_000
CANDIDATE_NODES = 180_000
SEARCH_TIMEOUT = 3.0


@dataclass(frozen=True)
class Score:
    cp: float
    mate: int | None = None

    @property
    def value(self) -> float:
        if self.mate is not None:
            return math.copysign(100_000 - min(999, abs(self.mate)) * 100, self.mate)
        return self.cp


@dataclass(frozen=True)
class Evaluation:
    sample: Sample
    moves: tuple[chess.Move, ...]
    probabilities: tuple[float, ...]
    losses: tuple[float, ...]
    human_loss: float


class OnnxPolicy:
    """Use the deployed bytes and normalize over every representable legal move."""

    def __init__(self, blob: bytes):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(blob, sess_options=options, providers=["CPUExecutionProvider"])

    def probabilities(self, board: chess.Board) -> dict[chess.Move, float]:
        policy = self.session.run(["policy"], {"planes": encode_planes(board)[None]})[0][0]
        legal = sorted((move for move in board.legal_moves if move.promotion in (None, chess.QUEEN)), key=str)
        logits = np.array([policy[move_index(move, board.turn)] for move in legal], dtype=np.float64)
        if not len(logits) or not np.isfinite(logits).all():
            raise ValueError("ONNX returned invalid legal policy logits")
        weights = np.exp(logits - logits.max())
        return dict(zip(legal, (weights / weights.sum()).tolist(), strict=True))


class StockfishEvaluator:
    """A fresh UCI game for each fixed-node search prevents cross-position hash reuse."""

    def __init__(self, policy: OnnxPolicy, path: str | None = None):
        executable = path or os.environ.get("STOCKFISH_PATH") or shutil.which("stockfish")
        if not executable:
            raise FileNotFoundError("Stockfish not found: set STOCKFISH_PATH or install stockfish")
        self.policy = policy
        self.engine = chess.engine.SimpleEngine.popen_uci(executable, timeout=SEARCH_TIMEOUT)
        try:
            self.engine.configure({"Threads": 1, "Hash": 16})
        except Exception:
            self.engine.quit()
            raise
        self.settings = {"name": self.engine.id.get("name", "Stockfish"), "rootNodes": ROOT_NODES,
                         "candidateNodes": CANDIDATE_NODES, "threads": 1, "hashMb": 16,
                         "nodes": CANDIDATE_NODES, "timeoutSeconds": SEARCH_TIMEOUT, "searchLimit": "nodes"}
        self.cache = OrderedDict()

    def close(self) -> None:
        try:
            self.engine.quit()
        except chess.engine.EngineTerminatedError:
            pass

    def evaluate(self, sample: Sample) -> Evaluation:
        board = sample.board
        probabilities = self.policy.probabilities(board)
        # Underpromotions have no distinct ONNX class. They remain legal engine/rule alternatives at the floor.
        for move in board.legal_moves:
            probabilities.setdefault(move, 1e-12)
        root = self._search(board, ROOT_NODES, None, min(3, board.legal_moves.count()))
        root = {move: Score(0) if _immediate_draw(board, move) else score for move, score in root.items()}
        root_winning = max(score.value for score in root.values()) > 100
        represented = [move for move in probabilities if move.promotion in (None, chess.QUEEN)]
        preferred = sorted(represented, key=lambda move: (-probabilities[move], move.uci()))
        preferred = [move for move in preferred if not root_winning or not _immediate_draw(board, move)][:8]
        checked = self._search(board, CANDIDATE_NODES, preferred, len(preferred)) if preferred else {}
        pool = list(dict.fromkeys([*root, *checked]))
        scores = _merge_scores(root, checked)
        # Score history separately, without changing the bot's candidate pool.
        if sample.played not in scores:
            scores.update(self._search(board, CANDIDATE_NODES, [sample.played], 1))
        draws = {move: _immediate_draw(board, move) for move in scores}
        scores = {move: Score(0) if draws[move] else score for move, score in scores.items()}
        best_cp = max(_cp(scores[move]) for move in pool)

        def loss(move):
            return loss_cp(best_cp, scores[move].cp)

        best = max((scores[move] for move in pool), key=lambda score: score.value)
        mates = [move for move in board.legal_moves if _mate_in_one(board, move)]
        if mates:
            pool = sorted(mates, key=str)
            for move in pool:
                scores[move] = Score(1000, 1)
            best_cp = 1000.0
        elif best.value > 90_000:
            pool = [move for move in pool if scores[move].value >= best.value]
        elif best_cp > 100:
            pool = [move for move in pool if not draws[move]]
        if not pool:
            raise RuntimeError("quality-v1 has no verified candidates")
        return Evaluation(sample, tuple(pool), tuple(probabilities[move] for move in pool),
                          tuple(loss(move) for move in pool), loss(sample.played))

    def _search(self, board: chess.Board, nodes: int, moves: list[chess.Move] | None, multipv: int) -> dict:
        moves = sorted(moves, key=str) if moves is not None else None
        # The Go UCI path resets counters and sends no history. Rules still use the replayed board.
        search_board = chess.Board(" ".join(board.fen().split()[:4]) + " 0 1")
        key = (search_board.fen(), nodes, None if moves is None else tuple(move.uci() for move in moves))
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        lines = self._exact_lines(search_board, nodes, moves, multipv)
        scores = {}
        for line in lines:
            if not line.get("pv") or "score" not in line:
                raise RuntimeError("Stockfish returned an incomplete evaluation")
            move = line["pv"][0]
            if move not in board.legal_moves or (moves is not None and move not in moves):
                raise RuntimeError("Stockfish returned an invalid root move")
            score = line["score"].pov(board.turn)
            mate = score.mate()
            cp = (1000 if mate > 0 else -1000) if mate is not None else score.score()
            if cp is None:
                raise RuntimeError("Stockfish returned no score")
            scores[move] = Score(max(-1000.0, min(1000.0, float(cp))), mate)
        # A clean node-limited search can end between PV slots. Go collect omits duplicate older slots.
        if not scores:
            raise RuntimeError("Stockfish returned no exact candidate lines")
        self.cache[key] = scores
        if len(self.cache) > 256:
            self.cache.popitem(last=False)
        return scores


    def _exact_lines(self, board: chess.Board, nodes: int, moves: list[chess.Move] | None, multipv: int) -> list[dict]:
        expired = threading.Event()

        def abort() -> None:
            expired.set()
            self.engine.close()

        # SimpleEngine.analysis() times out only on startup. The stream needs a total wall watchdog.
        watchdog = threading.Timer(SEARCH_TIMEOUT, abort)
        watchdog.daemon = True
        watchdog.start()
        slots = {}
        try:
            analysis = self.engine.analysis(board, chess.engine.Limit(nodes=nodes), multipv=multipv,
                                            root_moves=moves, game=object())
            for info in analysis:
                if info.get("lowerbound") or info.get("upperbound") or not info.get("pv") or "score" not in info:
                    continue
                slots[info.get("multipv", 1)] = info
        except Exception as error:
            if expired.is_set():
                raise TimeoutError("Stockfish search exceeded the three-second watchdog") from error
            raise
        finally:
            watchdog.cancel()
        if expired.is_set():
            raise TimeoutError("Stockfish search exceeded the three-second watchdog")
        return _collect(slots, multipv)


def _cp(score: Score) -> float:
    return max(-1000.0, min(1000.0, score.cp))


def _mate_in_one(board: chess.Board, move: chess.Move) -> bool:
    after = board.copy(stack=False)
    after.push(move)
    return after.is_checkmate()


def _immediate_draw(board: chess.Board, move: chess.Move) -> bool:
    after = board.copy()
    after.push(move)
    # chess.js isDraw includes current threefold and fifty-move draws, not prospective claims.
    return not after.is_checkmate() and (after.is_stalemate() or after.is_insufficient_material()
                                       or after.is_repetition(3) or after.is_fifty_moves())



def _merge_scores(root: dict[chess.Move, Score], checked: dict[chess.Move, Score]) -> dict[chess.Move, Score]:
    scores = dict(root)
    for move, score in checked.items():
        previous = scores.get(move)
        if previous is not None and max(previous.value, score.value) > 90_000:
            scores[move] = max((previous, score), key=lambda item: item.value)
        else:
            scores[move] = score
    return scores


def _collect(slots: dict[int, dict], multipv: int) -> list[dict]:
    """Match Go collect: prefer slot one's depth, then fill with older unique moves."""
    if 1 not in slots:
        return []
    depth = slots[1].get("depth", 0)
    result, seen = [], set()
    for current in (True, False):
        for index in range(1, multipv + 1):
            line = slots.get(index)
            if line is None:
                continue
            move = line["pv"][0]
            if move in seen or (line.get("depth", 0) >= depth) != current:
                continue
            seen.add(move)
            result.append(line)
    return result
