import hashlib
import io

import numpy as np
import pytest
from maia3.model_registry import resolve_model_spec

from skewer_ml.foundation_benchmark import compare_distributions, special_positions
from skewer_ml.maia_foundation import FOUNDATIONS, Foundation


def test_foundations_match_official_registry():
    assert set(FOUNDATIONS) == {"maia3-5m", "maia3-23m", "maia3-79m"}
    for name, foundation in FOUNDATIONS.items():
        spec = resolve_model_spec(name)
        assert spec.repo_id == foundation.repository
        assert spec.config["history"] == 8
        assert spec.config["num_blocks"] == 8
        assert spec.config["dim_emb"] == 128
        assert not spec.config["include_time_info"]
        assert len(foundation.revision) == 40
        assert len(foundation.sha256) == 64


def test_verified_cache_does_not_download(tmp_path, monkeypatch):
    content = b"verified checkpoint fixture"
    path = tmp_path / "model.pt"
    path.write_bytes(content)
    foundation = Foundation("test", "example/repository", "pinned", hashlib.sha256(content).hexdigest(), 100)

    def forbidden(*args, **kwargs):
        raise AssertionError("cached checkpoint must not use the network")

    monkeypatch.setattr("skewer_ml.maia_foundation.urlopen", forbidden)
    assert foundation.provision(path) == path


@pytest.mark.parametrize("content,bound", [(b"wrong", 100), (b"too large", 4)])
def test_bad_download_never_registers_checkpoint(tmp_path, monkeypatch, content, bound):
    foundation = Foundation("test", "example/repository", "pinned", hashlib.sha256(b"expected").hexdigest(), bound)
    monkeypatch.setattr("skewer_ml.maia_foundation.urlopen", lambda *args, **kwargs: io.BytesIO(content))
    path = tmp_path / "model.pt"
    with pytest.raises(ValueError):
        foundation.provision(path)
    assert not path.exists()
    assert not path.with_suffix(".download").exists()


def test_probability_comparison_detects_order_change():
    metrics = compare_distributions([np.array([2.0, 1.0])], [np.array([1.0, 2.0])])
    assert metrics["top1Agreement"] == 0
    assert metrics["meanTotalVariation"] > 0


def test_special_positions_include_every_promotion_type():
    for row in special_positions()[:2]:
        assert len([move for move in row.board.legal_moves if move.promotion]) == 4
