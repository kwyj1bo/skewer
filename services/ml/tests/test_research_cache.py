import json
from dataclasses import replace

import pytest
from test_human_data import games

from skewer_ml.human_data import positions
from skewer_ml.maia_training import TrainingConfig
from skewer_ml.research_cache import cache_identity, checked_cache


def test_validation_cache_rejects_changed_data_configuration_and_foundation(tmp_path):
    train, validation = games(10)[:7], positions(games(10)[7:])
    config = TrainingConfig(epochs=2)
    identity = cache_identity("maia3-5m", train, validation, config)
    (tmp_path / "validation.json").write_text(json.dumps({"cacheIdentity": identity}))
    assert checked_cache(tmp_path, identity)
    for expected in [cache_identity("maia3-23m", train, validation, config),
                     cache_identity("maia3-5m", train, validation, replace(config, epochs=3)),
                     cache_identity("maia3-5m", [replace(train[0], self_elo=2000), *train[1:]], validation, config)]:
        with pytest.raises(ValueError, match="cache identity"):
            checked_cache(tmp_path, expected)


def test_old_reports_without_provenance_are_not_silently_reused(tmp_path):
    (tmp_path / "validation.json").write_text('{"nll": 1.0}')
    with pytest.raises(ValueError, match="cache identity"):
        checked_cache(tmp_path, {"version": 1})


def test_context_cache_identity_accepts_explicit_feature_configuration():
    train, validation = games(10)[:7], positions(games(10)[7:])
    config = {"strategy": "context", "trainGames": 7, "useTimeControl": False}
    identity = cache_identity("maia3-5m", train, validation, config)
    assert identity["config"] == config
    changed = [replace(validation[0], time_control="600+5"), *validation[1:]]
    assert cache_identity("maia3-5m", train, changed, config) != identity


def test_inference_artifact_hashes_cover_only_present_policy_files(tmp_path):
    from skewer_ml.research_cache import artifact_hashes

    (tmp_path / "personal.pt").write_bytes(b"checkpoint")
    (tmp_path / "history.json").write_text("{}")
    (tmp_path / "resume.pt").write_bytes(b"not used for inference")
    hashes = artifact_hashes(tmp_path)
    assert set(hashes) == {"personal.pt", "history.json"}
    (tmp_path / "personal.pt").write_bytes(b"different checkpoint")
    assert artifact_hashes(tmp_path)["personal.pt"] != hashes["personal.pt"]
