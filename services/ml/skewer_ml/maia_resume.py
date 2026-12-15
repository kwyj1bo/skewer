"""Checkpoint identity and random states for reproducible Maia training resumes."""

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import torch

from .human_policy import UPSTREAM_REVISION


def resume_identity(policy, train, validation, config):
    # Record every upstream option conservatively, including the execution device.
    options = json.loads(json.dumps(vars(policy.cfg), sort_keys=True, default=str))
    return {"schema": 2, "config": asdict(config), "foundationSha256": hashlib.sha256(
                Path(policy.cfg.checkpoint_path).read_bytes()).hexdigest(),
            "model": policy.name, "upstreamRevision": UPSTREAM_REVISION, "options": options,
            "train": [row_identity(row) for row in train],
            "validation": [row_identity(row) for row in validation]}


def row_identity(row):
    return {"gameId": row.game_id, "ply": row.ply, "fen": row.board.fen(),
            "root": row.board.root().fen(), "history": [move.uci() for move in row.board.move_stack],
            "played": row.played.uci(), "selfElo": row.self_elo, "opponentElo": row.opponent_elo}


def random_states(device):
    states = {"cpu": torch.get_rng_state()}
    if str(device).startswith("mps"):
        states["mps"] = torch.mps.get_rng_state()
    elif str(device).startswith("cuda"):
        states["cuda"] = torch.cuda.get_rng_state_all()
    return states


def restore_random_states(states):
    torch.set_rng_state(states["cpu"].cpu())
    if "mps" in states:
        torch.mps.set_rng_state(states["mps"].cpu())
    if "cuda" in states:
        torch.cuda.set_rng_state_all([state.cpu() for state in states["cuda"]])
