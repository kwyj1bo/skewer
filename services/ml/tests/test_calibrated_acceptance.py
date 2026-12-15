from types import SimpleNamespace

from skewer_ml.maia_experiment import accept_calibrated_neural


def test_adaptation_cannot_displace_better_calibrated_generic(monkeypatch):
    import skewer_ml.maia_experiment as module
    monkeypatch.setattr(module, "CachedPolicy", lambda policy, rows: policy)
    monkeypatch.setattr(module, "fit_temperature", lambda policy, rows: 1.2)
    monkeypatch.setattr(module, "evaluate", lambda *args, **kwargs: {"nll": 1.05})
    original, adapted = object(), object()
    base, policy = SimpleNamespace(model=original), SimpleNamespace(model=adapted)
    metrics = {"personal": True, "base": {"nll": 1.2}, "tuned": {"nll": 1.1}}
    temperature = accept_calibrated_neural(policy, base, [], metrics, {"nll": 1.0}, 0.8)
    assert policy.model is original
    assert temperature == 0.8
    assert not metrics["personal"]
    assert metrics["neuralAcceptance"]["candidateCalibratedNll"] == 1.05


def test_accepted_calibrated_adaptation_keeps_its_weights(monkeypatch):
    import skewer_ml.maia_experiment as module
    monkeypatch.setattr(module, "CachedPolicy", lambda policy, rows: policy)
    monkeypatch.setattr(module, "fit_temperature", lambda policy, rows: 1.2)
    monkeypatch.setattr(module, "evaluate", lambda *args, **kwargs: {"nll": 0.9})
    adapted = object()
    policy = SimpleNamespace(model=adapted)
    metrics = {"personal": True}
    assert accept_calibrated_neural(policy, SimpleNamespace(model=object()), [], metrics, {"nll": 1.0}, 0.8) == 1.2
    assert policy.model is adapted and metrics["personal"]
