import json
from pathlib import Path

import pytest

from skewer_ml.calibration_quality import loss_cp, quality_probabilities

FIXTURE = Path(__file__).parent / "fixtures" / "quality-v1.json"


@pytest.mark.parametrize("case", json.loads(FIXTURE.read_text())["cases"], ids=lambda case: case["name"])
def test_browser_distribution_parity_fixture(case):
    assert quality_probabilities(case["candidates"], case["temperature"], case["penalty"]) == pytest.approx(
        case["expected"], abs=1e-14,
    )


def test_score_clamp_and_losses_are_in_mover_view():
    assert loss_cp(3000, 1200) == 0
    assert loss_cp(3000, -3000) == 1000
    assert loss_cp(-50, -150) == 100
    assert loss_cp(0, 100) == 0
