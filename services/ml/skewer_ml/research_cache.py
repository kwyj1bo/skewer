"""Reject stale validation reports instead of trusting directory names."""

import hashlib
import json
from dataclasses import asdict, is_dataclass

from .human_data import manifest
from .maia_foundation import FOUNDATIONS


def cache_identity(model, games, validation, config=None):
    configuration = asdict(config) if is_dataclass(config) else config
    rows = [(r.game_id, r.ply, r.board.root().fen(), [m.uci() for m in r.board.move_stack],
             r.board.fen(), r.played.uci(), r.self_elo, r.opponent_elo) for r in validation]
    identity = {"version": 1, "model": model, "foundationSha256": FOUNDATIONS[model].sha256,
            "training": manifest(games), "validationSha256": hashlib.sha256(json.dumps(rows).encode()).hexdigest(),
            "config": configuration}
    if configuration and configuration.get("strategy", "").startswith("context"):
        context = [(r.time_class, r.time_control, r.phase, r.pre_move_clock_cs) for r in validation]
        identity["contextSha256"] = hashlib.sha256(json.dumps(context).encode()).hexdigest()
    return identity


def artifact_hashes(directory):
    """Bind validation evidence to the exact files consumed at inference."""
    return {name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
            for name in ("personal.pt", "context.json", "history.json")
            if (directory / name).exists()}


def checked_cache(directory, expected):
    path = directory / "validation.json"
    if not path.exists():
        return None
    cached = json.loads(path.read_text())
    if cached.get("cacheIdentity") != expected:
        raise ValueError(f"validation cache identity mismatch: {directory}")
    return cached
