import chess
import numpy as np
import onnxruntime as ort
import pytest
import torch

from skewer_ml.bot import PlayerData, band_for, build_bot, fit_temperature, lichess_equivalent, split_by_game
from skewer_ml.bot_evaluate import evaluate_onnx, move_metrics
from skewer_ml.data import Positions
from skewer_ml.encoding import encode_board, move_index, planes_from_arrays
from skewer_ml.evaluate import legal_masks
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
    assert m["train_positions"] + m["val_positions"] + m["test_positions"] == len(data.pos)
    assert m["test"]["selected"]["top1"] > m["test"]["base"]["top1"]
    assert not m["dataset_limited"]
    assert m["test"]["deployed"]["positions"] == m["test_positions"]
    assert 0 <= m["test"]["deployed"]["top1"] <= 1

    # Compare unequal batches, including positions beyond the export's 1,024-position sample.
    assert len(data.pos) > 1024
    planes = planes_from_arrays(data.pos.bitboards, data.pos.castling, data.pos.ep)
    logits = torch.from_numpy(s.run(None, {"planes": planes})[0])
    masks, _ = legal_masks(data.pos)
    expected = move_metrics(logits.masked_fill(~torch.from_numpy(masks), float("-inf")), data.pos.move, m["temperature"])
    with open(path, "rb") as model_file:
        deployed = evaluate_onnx(model_file.read(), data.pos, m["temperature"], batch_size=257)
    assert deployed["positions"] == len(data.pos)
    for key in ("top1", "top3", "nll"):
        assert deployed[key] == pytest.approx(expected[key], abs=1e-6)


def test_all_time_class_does_not_filter_out_every_game():
    from skewer_ml.bot import load_player

    class Connection:
        def execute(self, query, params):
            assert params[:3] == (42, None, None)
            return self

        def fetchone(self):
            return (0, 0)

        def cursor(self, name):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def __iter__(self):
            return iter([])

    assert load_player(Connection(), 42, "all").games == 0


def test_independent_test_games_are_disjoint():
    from skewer_ml.bot import split_train_val_test

    data = synthetic_player(140)
    train, val, test = split_train_val_test(data.pos)
    assert len(train) + len(val) + len(test) == len(data.pos)
    assert len(test) > 100
    assert not set(train.game) & set(val.game)
    assert not set(train.game) & set(test.game)
    assert not set(val.game) & set(test.game)


@pytest.mark.parametrize("batch_size,temperature", [(0, 1.0), (512, 0), (512, float("nan"))])
def test_deployed_evaluation_rejects_invalid_options(batch_size, temperature):
    with pytest.raises(ValueError, match="must be positive"):
        evaluate_onnx(b"unused", synthetic_player(1).pos, temperature, batch_size=batch_size)


def test_deployed_evaluation_rejects_empty_dataset():
    with pytest.raises(ValueError, match="empty dataset"):
        evaluate_onnx(b"unused", synthetic_player().pos.take(np.array([], dtype=np.int64)))
