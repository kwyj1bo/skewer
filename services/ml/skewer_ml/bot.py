"""Personal opponent bots: a base band model fine-tuned on one player's moves.

Pipeline (one `ml.bot` job per player, idempotent):
  1. Load every move the player made from Postgres (positions + moves tables).
  2. Split by game: about 1 game in 7 is held out for evaluation.
  3. Start from the base model for the player's rating band; freeze the stem
     and the lower blocks (they encode general chess knowledge), fine-tune the
     upper blocks and heads with a small learning rate and early stopping.
  4. Fit a sampling temperature on held-out games (temperature scaling), so
     the bot's variety matches the player's.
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
from dataclasses import dataclass

import chess
import numpy as np
import psycopg
import torch
import torch.nn.functional as F

from .data import Positions
from .encoding import encode_board, planes_from_arrays
from .evaluate import legal_masks
from .export import to_int8
from .jobs import Job, Permanent
from .model import PolicyValueNet
from .train import load_model

log = logging.getLogger("skewer.bot")

BANDS = ["1100", "1500", "1900"]
MIN_POSITIONS = 600  # about 20 games; below this a personal model is mostly noise
MIN_CLOCK_CS = 2000  # skip moves made with under 20 s left: those are about the clock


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


@dataclass
class PlayerData:
    pos: Positions
    games: int


def load_player(conn: psycopg.Connection, player_id: int, time_class: str | None = None) -> PlayerData:
    """Every move the player made, optionally only in games of one time class
    (bullet habits differ from blitz ones, so a blitz bot trains on blitz)."""
    rows = conn.execute(
        """SELECT gm.game_id, gm.ply, p.fen, gm.move_uci, g.result, gm.white_moved, gm.clock_cs
           FROM game_moves gm
           JOIN positions p ON p.hash = gm.hash_before
           JOIN games g ON g.id = gm.game_id
           WHERE gm.mover_id = %s AND (%s::text IS NULL OR g.time_class = %s)
           ORDER BY gm.game_id, gm.ply""",
        (player_id, time_class, time_class),
    ).fetchall()
    bbs, cast, ep, mv, wdl, ply, game = [], [], [], [], [], [], []
    for game_id, p, fen, uci, result, white_moved, clock in rows:
        if clock is not None and clock < MIN_CLOCK_CS:
            continue
        board = chess.Board(fen)
        move = chess.Move.from_uci(uci)
        if move.promotion not in (None, chess.QUEEN) or move not in board.legal_moves:
            continue
        e = encode_board(board)
        f, t = move.from_square, move.to_square
        if board.turn == chess.BLACK:
            f, t = chess.square_mirror(f), chess.square_mirror(t)
        res = {"1-0": 1, "0-1": -1}.get(result, 0)
        bbs.append(e.bitboards)
        cast.append(e.castling)
        ep.append(e.ep)
        mv.append(f * 64 + t)
        wdl.append((res if white_moved else -res) + 1)
        ply.append(p)
        game.append(game_id)
    n = len(mv)
    pos = Positions(
        bitboards=np.array(bbs, dtype=np.uint64).reshape(n, 12), castling=np.array(cast, dtype=np.uint8),
        ep=np.array(ep, dtype=np.int8), move=np.array(mv, dtype=np.int64), wdl=np.array(wdl, dtype=np.int64),
        elo=np.zeros(n, dtype=np.int32), ply=np.array(ply, dtype=np.int32), clock=np.zeros(n, dtype=np.int32),
        game=np.array(game, dtype=np.uint32),
    )
    return PlayerData(pos, len(set(game)))


def split_by_game(pos: Positions, holdout: int = 7) -> tuple[Positions, Positions]:
    h = np.array([zlib.crc32(int(g).to_bytes(8, "little")) % holdout == 0 for g in pos.game])
    return pos.take(np.nonzero(~h)[0]), pos.take(np.nonzero(h)[0])


@torch.no_grad()
def masked_logits(model: PolicyValueNet, pos: Positions, masks: np.ndarray) -> torch.Tensor:
    model.eval()
    out = []
    for at in range(0, len(pos), 1024):
        sl = slice(at, at + 1024)
        x = torch.from_numpy(planes_from_arrays(pos.bitboards[sl], pos.castling[sl], pos.ep[sl]))
        p, _ = model(x)
        out.append(p.masked_fill(~torch.from_numpy(masks[sl]), float("-inf")))
    return torch.cat(out)


def move_metrics(logits: torch.Tensor, y: np.ndarray, temperature: float = 1.0) -> dict:
    yt = torch.from_numpy(y)
    top3 = logits.topk(3, dim=1).indices
    nll = F.cross_entropy(logits / temperature, yt).item()
    return {"top1": float((top3[:, 0] == yt).float().mean()), "top3": float((top3 == yt[:, None]).any(1).float().mean()),
            "nll": nll}


def fit_temperature(logits: torch.Tensor, y: np.ndarray) -> float:
    """Temperature that maximises held-out likelihood (temperature scaling)."""
    yt = torch.from_numpy(y)
    grid = np.round(np.arange(0.5, 2.01, 0.05), 2)
    losses = [F.cross_entropy(logits / t, yt).item() for t in grid]
    return float(grid[int(np.argmin(losses))])


def finetune(base: PolicyValueNet, train: Positions, val: Positions, val_masks: np.ndarray, *, freeze_blocks: int = 3,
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
        m = move_metrics(masked_logits(model, val, val_masks), val.move)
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
    train, val = split_by_game(pos)
    if len(val) < 100:
        raise Permanent(f"not enough held-out moves ({len(val)}); scout more games first")
    val_masks, _ = legal_masks(val)
    base_logits = masked_logits(base, val, val_masks)
    base_m = move_metrics(base_logits, val.move)
    t0 = time.time()
    tuned, history = finetune(base, train, val, val_masks)
    tuned_logits = masked_logits(tuned, val, val_masks)
    tuned_m = move_metrics(tuned_logits, val.move)
    use_personal = tuned_m["nll"] < base_m["nll"]
    chosen, chosen_logits = (tuned, tuned_logits) if use_personal else (base, base_logits)
    temp = fit_temperature(chosen_logits, val.move)
    x_val = planes_from_arrays(val.bitboards, val.castling, val.ep)
    x_train = planes_from_arrays(train.bitboards[:1024], train.castling[:1024], train.ep[:1024])
    path, export = to_int8(chosen, x_train, x_val, val.move, out_dir, "bot")
    metrics = {
        "base_model": base_name, "personal": use_personal, "games": player_data.games,
        "train_positions": len(train), "val_positions": len(val),
        "base": base_m, "tuned": tuned_m, "history": history, "temperature": temp,
        "train_seconds": round(time.time() - t0, 1), "export": export,
    }
    return path, metrics


def handle_bot(dsn: str, models_dir: str) -> callable:
    def handler(job: Job) -> None:
        player_id = int(job.payload["playerId"])
        with psycopg.connect(dsn) as conn:
            row = conn.execute("SELECT platform, username, ratings FROM players WHERE id = %s", (player_id,)).fetchone()
            if row is None:
                raise Permanent(f"player {player_id} not found")
            platform, username, ratings = row
            data = load_player(conn, player_id, job.payload.get("timeClass") or None)
            if len(data.pos) < MIN_POSITIONS:
                tc = job.payload.get("timeClass") or "all"
                raise Permanent(f"only {len(data.pos)} usable moves for {username} in {tc} games; "
                                f"a personal bot needs at least {MIN_POSITIONS} (about 20 games)")
            band = band_for(lichess_equivalent(platform, ratings or {}, job.payload.get("timeClass")))
            base_name = f"base-{band}"
            base = load_model(os.path.join(models_dir, f"{base_name}.pt"))
            with tempfile.TemporaryDirectory() as tmp:
                path, metrics = build_bot(data, base, base_name, tmp)
                with open(path, "rb") as f:
                    blob = f.read()
            sha = hashlib.sha256(blob).hexdigest()
            conn.execute(
                """INSERT INTO bot_models (player_id, base_model, personal, games, positions, temperature, onnx, sha256, metrics)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (player_id, base_name, metrics["personal"], data.games, len(data.pos), metrics["temperature"], blob, sha,
                 json.dumps(metrics)),
            )
            conn.commit()
            log.info("bot ready for %s: personal=%s top1 base %.3f -> tuned %.3f, T=%.2f", username, metrics["personal"],
                     metrics["base"]["top1"], metrics["tuned"]["top1"], metrics["temperature"])
    return handler
