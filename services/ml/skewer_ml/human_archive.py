"""Local experiment snapshots. Public game data stays outside ordinary Git history."""

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .human_data import HumanGame


def save_snapshot(path: Path, games: list[HumanGame]) -> None:
    rows = [{**asdict(game), "played_at": game.played_at.isoformat()} for game in games]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, separators=(",", ":")) + "\n")


def load_snapshot(path: Path) -> list[HumanGame]:
    rows = json.loads(path.read_text())
    return [HumanGame(**{**row, "played_at": datetime.fromisoformat(row["played_at"]),
                         "moves": tuple(row["moves"]), "clocks": tuple(row.get("clocks", ()))}) for row in rows]
