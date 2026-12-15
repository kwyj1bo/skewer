"""Independent checks that final inference cannot drift after a candidate freeze."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
from test_human_data import games

from skewer_ml import research_final
from skewer_ml.human_data import positions
from skewer_ml.maia_training import TrainingConfig
from skewer_ml.research_cache import cache_identity


def frozen_generic(tmp_path):
    directory = tmp_path / "opponent" / "maia3-5m" / "generic"
    directory.mkdir(parents=True)
    metadata = directory / "validation.json"
    metadata.write_text(json.dumps({"temperature": 1.0, "hasHistory": False}))
    spec = {"model": "maia3-5m", "variant": "generic",
            "files": {str(metadata.relative_to(tmp_path)): research_final.digest(metadata)}}
    return directory, spec


def test_final_generic_checks_foundation_checksum(tmp_path, monkeypatch):
    _, spec = frozen_generic(tmp_path)
    monkeypatch.setattr(research_final, "MaiaPolicy", lambda *args, **kwargs: SimpleNamespace(name="fake"))

    class ChangedFoundation:
        def verify(self, path):
            raise ValueError("foundation checksum changed")

    monkeypatch.setitem(research_final.FOUNDATIONS, "maia3-5m", ChangedFoundation())
    with pytest.raises(ValueError, match="foundation checksum changed"):
        research_final.load_candidate(tmp_path, "opponent", spec)


def test_final_rejects_personal_checkpoint_added_after_freeze(tmp_path, monkeypatch):
    directory, spec = frozen_generic(tmp_path)
    (directory / "personal.pt").write_bytes(b"not recorded in frozen manifest")
    spec["foundationSha256"] = "verified"
    original_digest = research_final.digest
    monkeypatch.setattr(research_final, "digest", lambda path: "verified" if str(path).startswith("runs/maia3/")
                        else original_digest(path))
    monkeypatch.setitem(research_final.FOUNDATIONS, "maia3-5m", SimpleNamespace(verify=lambda path: None))
    monkeypatch.setattr(research_final, "MaiaPolicy", lambda *args, **kwargs: SimpleNamespace(name="fake"))
    with pytest.raises(ValueError, match="unfrozen candidate artifact"):
        research_final.load_candidate(tmp_path, "opponent", spec)


def validated_candidate(tmp_path):
    directory = tmp_path / "maia3-5m" / "last2-7"
    directory.mkdir(parents=True)
    checkpoint = directory / "personal.pt"
    checkpoint.write_bytes(b"selected checkpoint")
    train, validation = games(10)[:7], positions(games(10)[7:])
    config = TrainingConfig(epochs=2)
    metadata = {"config": vars(config), "cacheIdentity": cache_identity("maia3-5m", train, validation, config),
                "artifactSha256": {"personal.pt": research_final.digest(checkpoint)},
                "hasHistory": False, "selectedNll": 1.0, "validation": {"nll": 1.0}, "temperature": 1.0}
    path = directory / "validation.json"
    path.write_text(json.dumps(metadata))
    return path, metadata, train, validation


def test_freeze_rejects_checkpoint_changed_after_validation(tmp_path):
    path, metadata, train, validation = validated_candidate(tmp_path)
    research_final.validate_candidate(path, metadata, train, validation)
    (path.parent / "personal.pt").write_bytes(b"different checkpoint")
    with pytest.raises(ValueError, match="artifacts differ from validation"):
        research_final.validate_candidate(path, metadata, train, validation)


def test_freeze_rejects_legacy_report_without_provenance(tmp_path):
    path, metadata, train, validation = validated_candidate(tmp_path)
    metadata.pop("cacheIdentity")
    path.write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match="cache identity"):
        research_final.validate_candidate(path, metadata, train, validation)


def test_freeze_rejects_stale_validation_dataset(tmp_path):
    path, metadata, train, validation = validated_candidate(tmp_path)
    with pytest.raises(ValueError, match="cache identity"):
        research_final.validate_candidate(path, metadata, train, validation[:-1])


def test_freeze_rejects_unmeasured_context_layer_on_tuned_checkpoint(tmp_path):
    path, metadata, train, validation = validated_candidate(tmp_path)
    context = path.parent / "context.json"
    context.write_text("{}")
    metadata["artifactSha256"][context.name] = research_final.digest(context)
    with pytest.raises(ValueError, match="inference files differ from variant"):
        research_final.validate_candidate(path, metadata, train, validation)


def test_freeze_rejects_selected_nll_from_another_policy(tmp_path):
    path, metadata, train, validation = validated_candidate(tmp_path)
    metadata["selectedNll"] = 0.5
    with pytest.raises(ValueError, match="NLL differs from measured policy"):
        research_final.validate_candidate(path, metadata, train, validation)


def test_freeze_rejects_changed_history_training_data(tmp_path):
    path, metadata, train, validation = validated_candidate(tmp_path)
    directory = path.parent.with_name(path.parent.name + "-full-history")
    path.parent.rename(directory)
    path = directory / path.name
    metadata["historyTrainingManifest"] = {"games": 100}
    path.write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match="history training data changed"):
        research_final.validate_candidate(path, metadata, train, validation)


def test_freeze_does_not_modify_already_frozen_study(tmp_path):
    frozen = tmp_path / "frozen.json"
    frozen.write_text("existing choices")
    with pytest.raises(ValueError, match="already frozen"):
        research_final.freeze(tmp_path)
    assert frozen.read_text() == "existing choices"


def test_final_reuses_neural_inference_across_policy_labels(tmp_path, monkeypatch):
    directory, spec = frozen_generic(tmp_path)
    rows = positions(games(1))[:2]
    calls = []

    class Policy:
        name = "fake"

        def logits(self, chunk):
            calls.append(len(chunk))
            return [np.zeros(row.board.legal_moves.count()) for row in chunk]

    monkeypatch.setattr(research_final, "load_candidate", lambda *args, **kwargs: Policy())
    caches = {}
    generic = research_final.candidate_predictions(tmp_path, "opponent", spec, rows, caches, history=False)
    selected = research_final.candidate_predictions(tmp_path, "opponent", spec, rows, caches, history=True)
    assert generic is selected
    assert calls == [2]
    assert (directory / "validation.json").exists()


def test_resnet_training_uses_only_train_and_validation(tmp_path, monkeypatch):
    train_games = games(10)[:7]
    validation = positions(games(10)[7:])
    captured = []

    def personalize(path, train, holdout, test, familiar):
        captured.append((train, holdout, test))
        return {"test": {"nll": 0.5}, "temperature": 1.0}, SimpleNamespace(model="weights")

    (tmp_path / "opponent").mkdir()
    monkeypatch.setattr(research_final, "personalize_resnet", personalize)
    monkeypatch.setattr(research_final, "save", lambda model, path, extra: research_final.Path(path).write_text(model))
    original_digest = research_final.digest
    monkeypatch.setattr(research_final, "digest", lambda path: "base-checksum" if str(path).startswith("models/")
                        else original_digest(path))
    spec = research_final.freeze_resnet(tmp_path, {"name": "opponent"}, train_games, validation)
    assert {r.game_id for r in captured[0][0]} == {g.id for g in train_games}
    assert captured[0][1] is validation
    assert captured[0][2] is validation
    assert spec["baseSha256"] == "base-checksum"
    assert len(spec["files"]) == 2
