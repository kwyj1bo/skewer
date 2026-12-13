"""Turns a Lichess database dump into training positions, one folder per rating band.

Usage (streams; stops when every band has enough positions):

    curl -s https://database.lichess.org/standard/lichess_db_standard_rated_2026-11.pgn.zst \\
      | zstd -dc | uv run python -m skewer_ml.etl --out data/bands --per-band 4000000

Filters (close to the Maia papers, so results are comparable):
  * rated blitz or rapid games (base time >= 3 minutes), normal endings only;
  * both players in the same band, so the moves reflect that band on both sides;
  * positions where the mover had less than 30 seconds are dropped: those
    moves are mostly about the clock, not the position.

Each game goes to train, val or test by a hash of its id, so no game is
split across sets.
"""

from __future__ import annotations

import argparse
import io
import multiprocessing as mp
import os
import re
import sys
import time
import zlib
from dataclasses import dataclass, field

import chess
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .encoding import encode_board, move_index

BANDS = {"1100": (1100, 1399), "1500": (1500, 1799), "1900": (1900, 2199)}
MIN_BASE_SECONDS = 180
MIN_CLOCK_SECONDS = 30
SHARD_ROWS = 250_000

HEADER = re.compile(r'^\[(\w+) "(.*)"\]$')
CLK = re.compile(r"%clk (\d+):(\d+):(\d+)")
COMMENT = re.compile(r"\{[^}]*\}")
MOVE_NUM = re.compile(r"^\d+\.+$")
RESULTS = {"1-0": 1, "0-1": -1, "1/2-1/2": 0}

SCHEMA = pa.schema(
    [(f"bb{i}", pa.uint64()) for i in range(12)]
    + [
        ("castling", pa.uint8()),
        ("ep", pa.int8()),
        ("move", pa.uint16()),
        ("result", pa.int8()),  # from the mover's view: 1 win, 0 draw, -1 loss
        ("elo", pa.uint16()),
        ("opp_elo", pa.uint16()),
        ("ply", pa.uint16()),
        ("clock", pa.int32()),  # mover's seconds before the move, -1 if unknown
        ("base", pa.int16()),
        ("split", pa.uint8()),  # 0 train, 1 val, 2 test
        ("game", pa.uint32()),
    ]
)


def band_of(elo: int) -> str | None:
    for name, (lo, hi) in BANDS.items():
        if lo <= elo <= hi:
            return name
    return None


def split_of(game_id: str) -> tuple[int, int]:
    h = zlib.crc32(game_id.encode())
    r = h % 100
    return (1 if r < 2 else 2 if r < 4 else 0), h


def accept(headers: dict[str, str]) -> str | None:
    """Returns the band if the game passes the filters."""
    event = headers.get("Event", "")
    if not event.startswith("Rated") or not ("Blitz" in event or "Rapid" in event):
        return None
    if headers.get("Result") not in RESULTS or headers.get("Termination", "Normal") not in ("Normal", "Time forfeit"):
        return None
    if headers.get("Variant", "Standard") != "Standard" or "FEN" in headers:
        return None
    try:
        base = int(headers.get("TimeControl", "-").split("+")[0])
        w, b = int(headers["WhiteElo"]), int(headers["BlackElo"])
    except (ValueError, KeyError):
        return None
    if base < MIN_BASE_SECONDS:
        return None
    bw, bb = band_of(w), band_of(b)
    return bw if bw is not None and bw == bb else None


def game_rows(headers: dict[str, str], movetext: str) -> list[tuple]:
    """Replays one game; returns a row per kept position."""
    result = RESULTS[headers["Result"]]
    w, b = int(headers["WhiteElo"]), int(headers["BlackElo"])
    base = int(headers["TimeControl"].split("+")[0])
    gid = headers.get("Site", "").rsplit("/", 1)[-1] or headers.get("Event", "") + headers.get("UTCTime", "")
    split, h = split_of(gid)
    # Pair each SAN with the clock comment that follows it.
    tokens: list[tuple[str, int]] = []
    pos = 0
    for m in re.finditer(r"\{[^}]*\}|[^\s{}]+", movetext):
        tok = m.group(0)
        if tok.startswith("{"):
            c = CLK.search(tok)
            if c and tokens:
                san, _ = tokens[-1]
                tokens[-1] = (san, int(c[1]) * 3600 + int(c[2]) * 60 + int(c[3]))
            continue
        if MOVE_NUM.match(tok) or tok in RESULTS or tok == "*":
            continue
        tokens.append((tok.rstrip("?!"), -1))
        pos += 1
    board = chess.Board()
    rows = []
    prev_clock = {chess.WHITE: base, chess.BLACK: base}
    for ply, (san, clk) in enumerate(tokens):
        try:
            mv = board.parse_san(san)
        except ValueError:
            break
        turn = board.turn
        clock_before = prev_clock[turn]
        if clk >= 0:
            prev_clock[turn] = clk
        keep = clock_before >= MIN_CLOCK_SECONDS and (mv.promotion in (None, chess.QUEEN))
        if keep:
            e = encode_board(board)
            mover_result = result if turn == chess.WHITE else -result
            elo, opp = (w, b) if turn == chess.WHITE else (b, w)
            rows.append((*e.bitboards, e.castling, e.ep, move_index(mv, turn), mover_result, elo, opp, ply,
                         clock_before, base, split, h))
        board.push(mv)
    return rows


def _work(item: tuple[str, dict[str, str], str]) -> tuple[str, list[tuple]]:
    band, headers, movetext = item
    try:
        return band, game_rows(headers, movetext)
    except Exception:  # noqa: BLE001 - a malformed game must not stop the run
        return band, []


def read_games(stream: io.TextIOBase):
    """Yields (headers, movetext) without parsing moves."""
    headers: dict[str, str] = {}
    moves: list[str] = []
    for line in stream:
        line = line.rstrip("\n")
        if line.startswith("["):
            if moves:
                yield headers, " ".join(moves)
                headers, moves = {}, []
            m = HEADER.match(line)
            if m:
                headers[m[1]] = m[2]
        elif line:
            moves.append(line)
    if moves:
        yield headers, " ".join(moves)


@dataclass
class BandWriter:
    out: str
    band: str
    rows: list[tuple] = field(default_factory=list)
    written: int = 0
    shard: int = 0

    def add(self, rows: list[tuple]) -> None:
        self.rows.extend(rows)
        if len(self.rows) >= SHARD_ROWS:
            self.flush()

    def flush(self) -> None:
        if not self.rows:
            return
        cols = list(zip(*self.rows))
        arrays = [pa.array(np.array(c), type=f.type) for c, f in zip(cols, SCHEMA)]
        d = os.path.join(self.out, self.band)
        os.makedirs(d, exist_ok=True)
        pq.write_table(pa.Table.from_arrays(arrays, schema=SCHEMA), os.path.join(d, f"part-{self.shard:04d}.parquet"),
                       compression="zstd")
        self.written += len(self.rows)
        self.shard += 1
        self.rows = []

    @property
    def total(self) -> int:
        return self.written + len(self.rows)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/bands")
    ap.add_argument("--per-band", type=int, default=3_000_000)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    args = ap.parse_args(argv)

    writers = {b: BandWriter(args.out, b) for b in BANDS}
    seen = accepted = 0
    t0 = time.time()

    def candidates():
        nonlocal seen, accepted
        for headers, movetext in read_games(sys.stdin):
            # Checked before the filters: once every band is full, nothing is yielded any more.
            if all(w.total >= args.per_band for w in writers.values()):
                return
            seen += 1
            band = accept(headers)
            if band is None or writers[band].total >= args.per_band:
                continue
            accepted += 1
            yield band, headers, movetext

    with mp.Pool(args.workers) as pool:
        for i, (band, rows) in enumerate(pool.imap(_work, candidates(), chunksize=64)):
            w = writers[band]
            if w.total < args.per_band:
                w.add(rows[: args.per_band - w.total])
            if i % 20_000 == 0:
                done = ", ".join(f"{b}: {w.total:,}" for b, w in writers.items())
                print(f"[{time.time() - t0:6.0f}s] games seen {seen:,}, kept {accepted:,} | {done}", file=sys.stderr, flush=True)
            if all(w.total >= args.per_band for w in writers.values()):
                pool.terminate()
                break
    for w in writers.values():
        w.flush()
    print(f"done in {time.time() - t0:.0f}s: seen {seen:,} games, kept {accepted:,}; "
          + ", ".join(f"{b}={w.written:,}" for b, w in writers.items()), file=sys.stderr)


if __name__ == "__main__":
    main()
