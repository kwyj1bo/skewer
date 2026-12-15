"""Reserve fresh chronological game sets before predictions or model selection."""

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from .human_archive import load_snapshot, save_snapshot
from .human_data import deduplicate, load_games, manifest

COHORTS = [(1087, "blitz"), (6545, "blitz"), (14606, "blitz"), (15173, "blitz"), (6545, "rapid")]
CUTOFF = datetime(2025, 8, 1, tzinfo=UTC)


def reserve(games, spent_fingerprints, validation_games=30, final_games=30):
    ordered = deduplicate(games)
    eligible = [g for g in ordered if g.played_at >= CUTOFF and g.fingerprint not in spent_fingerprints]
    if len(eligible) < validation_games + final_games:
        raise ValueError("not enough fresh games after pretraining for fixed holdouts")
    test_start = eligible[-final_games].played_at
    final = [g for g in eligible if g.played_at >= test_start]
    before = [g for g in ordered if g.played_at < test_start]
    val_start = before[-validation_games].played_at
    validation = [g for g in before if g.played_at >= val_start]
    train = [g for g in before if g.played_at < val_start]
    if not train or not validation or not final:
        raise ValueError("reservation needs nonempty train, validation, and final partitions")
    assert not {g.fingerprint for g in train + validation} & {g.fingerprint for g in final}
    return train, validation, final


def prepare(folder: Path):
    if folder.exists():
        raise ValueError("study folder already exists; do not silently replace reserved games")
    spent, prior = set(), {}
    for path in sorted(Path("runs/maia3/datasets").glob("*.json")):
        spent.update(g.fingerprint for g in load_snapshot(path))
        prior[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    records = []
    with psycopg.connect(os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for player_id, time_class in COHORTS:
            train, validation, final = reserve(load_games(conn, player_id, time_class), spent)
            name = f"{player_id}-{time_class}"
            for partition, games in (("train", train), ("validation", validation), ("final", final)):
                save_snapshot(folder / name / f"{partition}.json", games)
            records.append({"name": name, "playerId": player_id, "timeClass": time_class,
                            "partitions": {"train": manifest(train), "validation": manifest(validation),
                                           "final": manifest(final)},
                            "files": {p: hashlib.sha256((folder / name / f"{p}.json").read_bytes()).hexdigest()
                                      for p in ("train", "validation", "final")}})
    protocol = {"schema": 1, "createdUtc": datetime.now(UTC).isoformat(), "seed": 7,
                "priorArchives": prior, "pretrainingFirstAllowedUtc": CUTOFF.isoformat(),
                "selection": "per-opponent minimum validation NLL; final evaluated once after freeze",
                "cohorts": records}
    (folder / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    return protocol


def verified_games(folder: Path, cohort, partition):
    path = folder / cohort["name"] / f"{partition}.json"
    if hashlib.sha256(path.read_bytes()).hexdigest() != cohort["files"][partition]:
        raise ValueError("reserved dataset changed")
    return load_snapshot(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("runs/personalization/study-v2"))
    args = parser.parse_args()
    for cohort in prepare(args.out)["cohorts"]:
        print(cohort["name"], {k: v["games"] for k, v in cohort["partitions"].items()})


if __name__ == "__main__":
    main()
