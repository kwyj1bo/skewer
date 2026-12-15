"""Personal opponent bots: a base band model fine-tuned on one player's moves.

Pipeline (one `ml.bot` job per player and time class, idempotent):
  1. Load every move the player made from Postgres (positions + moves tables).
  2. Split by game into training, validation, and independent test games.
  3. Start from the base model for the player's rating band; freeze the stem
     and the lower blocks (they encode general chess knowledge), fine-tune the
     upper blocks and heads with a small learning rate and early stopping.
  4. Fit a sampling temperature on held-out games (temperature scaling), to
     calibrate move probabilities; this does not reproduce the player exactly.
  5. Keep the personal model only if it predicts the held-out moves better
     than the base model; otherwise the base model is served.
  6. Export to int8 ONNX and store it in Postgres (bot_models).
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import tempfile
import time
import zlib

import numpy as np
import psycopg
import torch
import torch.nn.functional as F

from .bot_data import MIN_POSITIONS, PlayerData, load_player, split_train_val_test
from .bot_evaluate import evaluate_onnx, evaluate_positions
from .calibrate import enqueue_calibration
from .calibration_fit import queued_calibration
from .data import Positions
from .encoding import planes_from_arrays
from .export import to_int8
from .jobs import Job, Permanent, check_claim
from .model import PolicyValueNet
from .train import load_model

log = logging.getLogger("skewer.bot")

BANDS = ["1100", "1500", "1900"]


def lichess_equivalent(platform: str, ratings: dict[str, int], time_class: str | None = None) -> int | None:
    """Best rating for choosing a band, on a Lichess-like scale.

    Chess.com ratings run lower than Lichess ones for the same strength; we use
    a flat +300 for blitz/rapid as a rough mapping (documented as approximate).
    """
    if not ratings:
        return None
    order = [time_class] if time_class else []
    order += ["blitz", "rapid", "classical", "bullet"]
    for tc in order:
        if tc and tc in ratings:
            r = int(ratings[tc])
            return r + 300 if platform == "chesscom" else r
    return None


def band_for(rating: int | None) -> str:
    if rating is None or rating < 1450:
        return "1100"
    if rating < 1850:
        return "1500"
    return "1900"


def split_by_game(pos: Positions, holdout: int = 7) -> tuple[Positions, Positions]:
    h = np.array([zlib.crc32(int(g).to_bytes(8, "little")) % holdout == 0 for g in pos.game])
    return pos.take(np.nonzero(~h)[0]), pos.take(np.nonzero(h)[0])


def fit_temperature(logits: torch.Tensor, y: np.ndarray) -> float:
    """Temperature that maximises held-out likelihood (temperature scaling)."""
    yt = torch.from_numpy(y)
    grid = np.round(np.arange(0.5, 2.01, 0.05), 2)
    losses = [F.cross_entropy(logits / t, yt).item() for t in grid]
    return float(grid[int(np.argmin(losses))])


def finetune(base: PolicyValueNet, train: Positions, val: Positions, val_masks: np.ndarray | None = None, *, freeze_blocks: int = 3,
             lr: float = 5e-4, max_epochs: int = 12, patience: int = 2, batch: int = 256, seed: int = 7) -> tuple[PolicyValueNet, list[dict]]:
    torch.manual_seed(seed)
    model = copy.deepcopy(base).cpu()
    for p in model.stem.parameters():
        p.requires_grad = False
    for b in model.blocks[:freeze_blocks]:
        for p in b.parameters():
            p.requires_grad = False
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=1e-3)
    rng = np.random.default_rng(seed)
    best_state, best_nll, bad = copy.deepcopy(model.state_dict()), float("inf"), 0
    history = []
    for epoch in range(1, max_epochs + 1):
        model.train()
        # Frozen blocks keep their batch-norm statistics from the base data.
        for b in model.blocks[:freeze_blocks]:
            b.eval()
        model.stem.eval()
        order = rng.permutation(len(train))
        for at in range(0, len(order), batch):
            x, y, v = train.batch(order[at: at + batch], torch.device("cpu"))
            p, vl = model(x)
            loss = F.cross_entropy(p, y) + 0.25 * F.cross_entropy(vl, v)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
        m = evaluate_positions(model, val)[0]
        m["epoch"] = epoch
        history.append(m)
        if m["nll"] < best_nll - 1e-4:
            best_nll, best_state, bad = m["nll"], copy.deepcopy(model.state_dict()), 0
        else:
            bad += 1
            if bad >= patience:
                break
    model.load_state_dict(best_state)
    return model.eval(), history


def build_bot(player_data: PlayerData, base: PolicyValueNet, base_name: str, out_dir: str) -> tuple[str, dict]:
    pos = player_data.pos
    train, val, test = split_train_val_test(pos)
    if len(train) == 0 or len(val) < 100:
        raise Permanent(f"not enough held-out moves ({len(val)}); scout more games first")
    base_m = evaluate_positions(base, val)[0]
    t0 = time.time()
    tuned, history = finetune(base, train, val)
    tuned_m = evaluate_positions(tuned, val)[0]
    use_personal = tuned_m["nll"] < base_m["nll"]
    chosen = tuned if use_personal else base
    temperatures = np.round(np.arange(0.5, 2.01, 0.05), 2)
    calibration = evaluate_positions(chosen, val, temperatures)
    temp = float(temperatures[int(np.argmin([m["nll"] for m in calibration]))])
    export_val = val.take(np.arange(min(len(val), 1024)))
    x_val = planes_from_arrays(export_val.bitboards, export_val.castling, export_val.ep)
    x_train = planes_from_arrays(train.bitboards[:1024], train.castling[:1024], train.ep[:1024])
    path, export = to_int8(chosen, x_train, x_val, export_val.move, out_dir, "bot")
    test_metrics = None
    if len(test):
        test_metrics = {
            "base": evaluate_positions(base, test)[0],
            "selected": evaluate_positions(chosen, test, (temp,))[0],
            "deployed": evaluate_onnx(path, test, temp),
        }
    metrics = {
        "available_positions": player_data.available_positions,
        "available_games": player_data.available_games,
        "sampled_positions": player_data.sampled_positions,
        "loaded_positions": len(pos), "position_limit": player_data.position_limit,
        "training_scope": "all_stored_eligible_positions" if player_data.position_limit is None else "most_recent_stored_positions",
        "dataset_limited": player_data.position_limit is not None and player_data.available_positions is not None and player_data.available_positions > player_data.position_limit,
        "test": test_metrics, "test_positions": len(test),
        "train_games": len(set(train.game)), "val_games": len(set(val.game)), "test_games": len(set(test.game)),
        "base_model": base_name, "personal": use_personal, "games": player_data.games,
        "train_positions": len(train), "val_positions": len(val),
        "base": base_m, "tuned": tuned_m, "history": history, "temperature": temp,
        "train_seconds": round(time.time() - t0, 1), "export": export,
        "export_validation_positions": len(export_val),
    }
    return path, metrics


def handle_bot(dsn: str, models_dir: str) -> callable:
    def handler(job: Job) -> None:
        player_id = int(job.payload["playerId"])
        time_class = job.payload.get("timeClass") or "all"
        if time_class not in {"all", "bullet", "blitz", "rapid", "classical", "correspondence"}:
            raise Permanent("invalid timeClass")
        with psycopg.connect(dsn) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            if conn.execute("SELECT EXISTS(SELECT 1 FROM bot_models WHERE training_job_id=%s)", (job.id,)).fetchone()[0]:
                return
            row = conn.execute("SELECT platform, username, ratings FROM players WHERE id = %s", (player_id,)).fetchone()
            if row is None:
                raise Permanent(f"player {player_id} not found")
            platform, username, ratings = row
            data = load_player(conn, player_id, time_class, max_positions=None if job.payload.get("fullHistory", False) else 100_000)
            if len(data.pos) < MIN_POSITIONS:
                tc = job.payload.get("timeClass") or "all"
                raise Permanent(f"only {len(data.pos)} usable moves for {username} in {tc} games; "
                                f"a personal bot needs at least {MIN_POSITIONS} (about 20 games)")
            band = band_for(lichess_equivalent(platform, ratings or {}, job.payload.get("timeClass")))
            base_name = f"base-{band}"
            base = load_model(os.path.join(models_dir, f"{base_name}.pt"))
            with tempfile.TemporaryDirectory() as tmp:
                path, metrics = build_bot(data, base, base_name, tmp)
                metrics["timeClass"] = time_class
                metrics["historyScope"] = "full_public" if job.payload.get("fullHistory", False) else "recent"
                metrics["coverage"] = None
                fetch_id = job.payload.get("fetchJobId")
                if fetch_id is not None:
                    coverage = conn.execute(
                        """SELECT complete, fetched_games, new_games, full_history FROM bot_fetch_runs
                           WHERE job_id=%s AND player_id=%s AND time_class=%s""",
                        (fetch_id, player_id, time_class),
                    ).fetchone()
                    if coverage is None or not coverage[0] or coverage[3] != job.payload.get("fullHistory", False):
                        raise Permanent("fetch coverage is missing or incomplete")
                    metrics["coverage"] = {"complete": coverage[0], "fetchedGames": coverage[1], "newGames": coverage[2]}
                elif job.payload.get("fullHistory", False):
                    raise Permanent("full history training requires completed fetch coverage")
                with open(path, "rb") as f:
                    blob = f.read()
            sha = hashlib.sha256(blob).hexdigest()
            metrics["calibration"] = queued_calibration(sha)
            check_claim(conn, job)
            inserted = conn.execute(
                """INSERT INTO bot_models (player_id, base_model, personal, games, positions, temperature, onnx, sha256, metrics, time_class, training_job_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (training_job_id) DO NOTHING RETURNING id""",
                (player_id, base_name, metrics["personal"], data.games, len(data.pos), metrics["temperature"], blob, sha,
                 json.dumps(metrics), time_class, job.id),
            ).fetchone()
            if inserted is not None:
                enqueue_calibration(conn, player_id, inserted[0], time_class)
            conn.commit()
            log.info("bot ready for %s: personal=%s top1 base %.3f -> tuned %.3f, T=%.2f", username, metrics["personal"],
                     metrics["base"]["top1"], metrics["tuned"]["top1"], metrics["temperature"])
    return handler
