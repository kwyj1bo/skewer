import chess
import numpy as np
import onnxruntime as ort
import torch

from skewer_ml.bot import PlayerData, band_for, build_bot, fit_temperature, lichess_equivalent, split_by_game
from skewer_ml.data import Positions
from skewer_ml.encoding import encode_board, move_index
from skewer_ml.model import ModelConfig, PolicyValueNet


def synthetic_player(games: int = 60, seed: int = 0) -> PlayerData:
    """A 'player' with a strong habit: always the first legal move in python-chess order, for 12 plies."""
    rng = np.random.default_rng(seed)
    rows = []
    for g in range(games):
        b = chess.Board()
        for _ in range(int(rng.integers(2, 6))):  # random opening so positions differ
            b.push(list(b.legal_moves)[int(rng.integers(0, b.legal_moves.count()))])
        for ply in range(12):
            if b.is_game_over():
                break
            mv = next(m for m in b.legal_moves if m.promotion in (None, chess.QUEEN))
            e = encode_board(b)
            rows.append((e, move_index(mv, b.turn), ply, g))
            b.push(mv)
    n = len(rows)
    pos = Positions(
        bitboards=np.array([r[0].bitboards for r in rows], dtype=np.uint64), castling=np.array([r[0].castling for r in rows], dtype=np.uint8),
        ep=np.array([r[0].ep for r in rows], dtype=np.int8), move=np.array([r[1] for r in rows], dtype=np.int64),
        wdl=np.ones(n, dtype=np.int64), elo=np.zeros(n, dtype=np.int32), ply=np.array([r[2] for r in rows], dtype=np.int32),
        clock=np.zeros(n, dtype=np.int32), game=np.array([r[3] for r in rows], dtype=np.uint32),
    )
    return PlayerData(pos, games)


def test_bands_and_rating_mapping():
    assert band_for(lichess_equivalent("chesscom", {"blitz": 1400})) == "1500"
    assert band_for(lichess_equivalent("lichess", {"rapid": 2000}, "rapid")) == "1900"
    assert band_for(lichess_equivalent("upload", {})) == "1100"


def test_split_keeps_games_whole():
    data = synthetic_player()
    train, val = split_by_game(data.pos)
    assert len(train) + len(val) == len(data.pos)
    assert not set(train.game.tolist()) & set(val.game.tolist())


def test_temperature_scaling_prefers_sharper_when_overconfident_is_right():
    logits = torch.tensor([[2.0, 0.0, 0.0]] * 50)
    y = np.zeros(50, dtype=np.int64)
    assert fit_temperature(logits, y) == 0.5  # always right: sharpen as far as the grid allows


def test_build_bot_learns_a_habit_and_exports(tmp_path):
    torch.manual_seed(0)
    base = PolicyValueNet(ModelConfig(blocks=4, channels=16)).eval()
    data = synthetic_player(games=140)
    path, m = build_bot(data, base, "base-test", str(tmp_path))
    assert m["personal"] and m["tuned"]["top1"] > m["base"]["top1"] + 0.2
    s = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
    out = s.run(None, {"planes": np.zeros((2, 17, 8, 8), dtype=np.float32)})
    assert out[0].shape == (2, 4096) and out[1].shape == (2, 3)
    assert 0.5 <= m["temperature"] <= 2.0
