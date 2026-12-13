"""Quality matching fits use injected evaluations, never a live chess engine."""

import copy

import chess
import numpy as np
import pytest

from skewer_ml.calibration_data import Sample, game_bucket
from skewer_ml.calibration_fit import Calibrator, cluster_ci, queued_calibration
from skewer_ml.calibration_policy import Evaluation


def samples(bucket, games=12, phases=("opening", "middlegame")):
    ids = [game for game in range(1, 5000) if game_bucket(game) == bucket][:games]
    return [Sample(game, phase_index + 1, chess.Board(), chess.Move.from_uci("d2d4"), phase)
            for game in ids for phase_index, phase in enumerate(phases)]


class Evaluator:
    def __init__(self, human=30, test_human=None, losses=(0.0, 100.0)):
        self.settings = {"name": "Test engine", "rootNodes": 60_000, "candidateNodes": 180_000,
                         "threads": 1, "hashMb": 16}
        self.human = human
        self.test_human = test_human
        self.losses = losses
        self.seen = []

    def evaluate(self, sample):
        self.seen.append(sample)
        human = self.test_human if game_bucket(sample.game_id) == 1 and self.test_human is not None else self.human
        return Evaluation(sample, (chess.Move.from_uci("e2e4"), chess.Move.from_uci("d2d4")),
                          (0.5, 0.5), self.losses, human)

    def close(self):
        pass


def run(evaluator, validation=None, test=None, temperature=1):
    progress = []
    result = Calibrator(evaluator, temperature).run(
        validation if validation is not None else samples(0), test if test is not None else samples(1),
        queued_calibration("sha"), lambda value: progress.append(copy.deepcopy(value)),
    )
    return result, progress


def test_continuous_fit_matches_expected_mean_without_grid_bias():
    artifact, progress = run(Evaluator())
    assert artifact["parameters"]["penalty"] == pytest.approx(np.log(70 / 30), abs=2e-6)
    expected = 30
    assert artifact["test"]["botMeanLossCp"] == pytest.approx(expected, abs=1e-4)
    assert artifact["test"]["moveMatch"] == pytest.approx(expected / 100, abs=1e-6)
    assert artifact["test"]["gapCp"] == pytest.approx(expected - 30, abs=1e-4)
    assert artifact["test"]["meanLossCi95"] == pytest.approx([expected - 30] * 2, abs=1e-4)
    assert artifact["status"] == "ready"
    assert artifact["test"]["games"] == 12
    assert len(progress) == 49
    assert progress[-1]["status"] == "running"
    assert progress[-1]["progress"] == {"partition": "test", "completed": 24, "total": 24}


def test_test_outcomes_never_change_penalties_and_discrepancy_is_limited():
    first, _ = run(Evaluator(test_human=30))
    second, progress = run(Evaluator(test_human=900))
    assert first["parameters"] == second["parameters"]
    assert first["phases"] == second["phases"]
    assert second["status"] == "limited"
    assert "differs" in second["reason"]
    fitted = next(value for value in progress if value["validation"].get("humanMeanLossCp") == 30)
    assert fitted["parameters"] == second["parameters"]
    assert fitted["progress"]["partition"] == "validation"


def test_phase_fit_requires_both_positions_and_games():
    artifact, _ = run(Evaluator(), validation=samples(0, games=24))
    assert set(artifact["phases"]) == {"opening", "middlegame"}
    for phase in artifact["phases"].values():
        assert phase["penalty"] == pytest.approx(np.log(70 / 30), abs=2e-6)
    artifact, _ = run(Evaluator(), validation=samples(0))
    assert artifact["phases"] == {}


def test_global_and_phase_fit_break_ties_toward_smallest_penalty():
    artifact, _ = run(Evaluator(human=0, losses=(0, 0)), validation=samples(0, games=24))
    assert artifact["parameters"]["penalty"] == 0
    assert artifact["phases"]["opening"]["penalty"] == 0


@pytest.mark.parametrize("validation,test", [(samples(0, games=11), samples(1)),
                                               (samples(0), samples(1, phases=("opening",))),
                                               ([], [])])
def test_insufficient_never_calls_evaluator(validation, test):
    evaluator = Evaluator()
    result, progress = run(evaluator, validation, test)
    assert result["status"] == "insufficient"
    assert not evaluator.seen and not progress
    assert result["completedAt"]


def test_rejects_overlap_and_training_games():
    with pytest.raises(ValueError, match="overlap"):
        run(Evaluator(), test=samples(0))
    training = next(game for game in range(5000) if game_bucket(game) == 2)
    with pytest.raises(ValueError, match="training split"):
        run(Evaluator(), validation=[Sample(training, 1, chess.Board(), chess.Move.from_uci("e2e4"), "opening")])


def test_temperature_and_probability_floor():
    item = Evaluation(samples(0)[0], (chess.Move.from_uci("e2e4"), chess.Move.from_uci("d2d4")),
                      (0.8, 0.2), (0, 0), 0)
    calibrated = Calibrator(Evaluator(), temperature=2)
    assert calibrated.weights(item, 0) == pytest.approx([2 / 3, 1 / 3])
    zero = Evaluation(item.sample, item.moves, (0, 0), (0, 100), 0)
    assert calibrated.weights(zero, 0) == pytest.approx([0.5, 0.5])
    assert np.isfinite(calibrated.weights(zero, 64)).all()
    with pytest.raises(ValueError, match="temperature"):
        Calibrator(Evaluator(), float("nan"))


def test_cluster_ci_keeps_correlated_positions_together():
    source = samples(1)
    evaluated = [Evaluator().evaluate(sample) for sample in source]
    values = [0 if index < 12 else 100 for index in range(24)]
    interval = cluster_ci(evaluated, values)
    assert interval == cluster_ci(evaluated, values)
    assert interval[0] < 30 and interval[1] > 70
    # Each game has one zero and one 100. Resampling positions would invent uncertainty.
    assert cluster_ci(evaluated, [0, 100] * 12) == [50, 50]


def test_evaluator_errors_propagate_without_terminal_artifact():
    class Broken(Evaluator):
        def evaluate(self, sample):
            raise RuntimeError("engine stopped")

    with pytest.raises(RuntimeError, match="engine stopped"):
        run(Broken())


def test_wide_uncertainty_is_limited_even_when_mean_gap_is_zero():
    lower = {sample.game_id for partition in (samples(0), samples(1)) for sample in partition[:12]}

    class Wide(Evaluator):
        def evaluate(self, sample):
            result = super().evaluate(sample)
            return Evaluation(sample, result.moves, result.probabilities, (0, 1000),
                              0 if sample.game_id in lower else 1000)

    result, _ = run(Wide())
    assert result["test"]["gapCp"] == 0
    assert result["status"] == "limited"
    assert "uncertainty" in result["reason"] and "50 cp" in result["reason"]
