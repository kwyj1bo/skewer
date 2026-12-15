import shutil

import numpy as np
import pytest
from test_human_data import games

from skewer_ml.human_data import positions
from skewer_ml.human_quality import evaluate_quality


def test_reference_human_quality_is_independent_of_the_compared_model():
    if not shutil.which("stockfish"):
        pytest.skip("Stockfish not installed")

    class Policy:
        def __init__(self, reverse):
            self.reverse = reverse

        def logits(self, rows):
            return [np.arange(row.board.legal_moves.count(), dtype=float) * self.reverse for row in rows]

    rows = positions(games(2))
    first = evaluate_quality(Policy(1), rows, 4)
    second = evaluate_quality(Policy(-1), rows, 4)
    assert first["overall"]["human"] == second["overall"]["human"]
    assert first["phases"]["opening"]["human"] == second["phases"]["opening"]["human"]
