"""Reserve fresh chronological game sets before predictions or model selection."""

import argparse
import hashlib
import json
import os
import tempfile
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
    if len(before) <= validation_games:
        raise ValueError("timestamp ties leave too few games before the final partition")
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
    spent, prior, prior_players = set(), {}, set()
    for path in sorted(Path("runs/maia3/datasets").glob("*.json")):
        spent.update(g.fingerprint for g in load_snapshot(path))
        prior[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        if path.name.split("-")[0].isdigit():
            prior_players.add(int(path.name.split("-")[0]))
    partitioned = {}
    with psycopg.connect(os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for player_id, time_class in COHORTS:
            train, validation, final = reserve(load_games(conn, player_id, time_class), spent)
            partitioned[f"{player_id}-{time_class}"] = {"train": train, "validation": validation, "final": final}
    integrity = validate_partitions(partitioned)
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{folder.name}-", dir=folder.parent) as temporary:
        staging = Path(temporary) / "study"
        staging.mkdir()
        records = []
        for player_id, time_class in COHORTS:
            name = f"{player_id}-{time_class}"
            partitions = partitioned[name]
            for partition, games in partitions.items():
                save_snapshot(staging / name / f"{partition}.json", games)
            records.append({"name": name, "playerId": player_id, "timeClass": time_class,
                            "evaluationType": "retrospective_returning_player" if player_id in prior_players else "new_cohort_retrospective",
                            "partitions": {key: manifest(games) for key, games in partitions.items()},
                            "files": {key: hashlib.sha256((staging / name / f"{key}.json").read_bytes()).hexdigest()
                                      for key in partitions}})
        protocol = protocol_metadata(records, prior, integrity)
        (staging / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
        if folder.exists():
            raise ValueError("study folder appeared during preparation")
        staging.rename(folder)
    return protocol


def validate_partitions(partitioned):
    """Check game identities and dates only; never run predictions on final positions."""
    development = {game.fingerprint for parts in partitioned.values()
                   for key in ("train", "validation") for game in parts[key]}
    final_owners = {}
    for name, parts in partitioned.items():
        if any(not parts[key] for key in ("train", "validation", "final")):
            raise ValueError(f"empty reserved partition in {name}")
        if (max(g.played_at for g in parts["train"]) >= min(g.played_at for g in parts["validation"])
                or max(g.played_at for g in parts["validation"]) >= min(g.played_at for g in parts["final"])):
            raise ValueError(f"reserved partitions are not strictly chronological in {name}")
        if {g.fingerprint for g in parts["train"]} & {g.fingerprint for g in parts["validation"]}:
            raise ValueError(f"training and validation games overlap in {name}")
        for game in parts["final"]:
            if game.played_at < CUTOFF:
                raise ValueError(f"final game precedes pretraining cutoff in {name}")
            if game.fingerprint in development:
                raise ValueError(f"final game overlaps study training or validation in {name}")
            if game.fingerprint in final_owners:
                raise ValueError(f"duplicate final game across {final_owners[game.fingerprint]} and {name}")
            final_owners[game.fingerprint] = name
    return {"finalUniqueGames": len(final_owners), "crossCohortFinalDevelopmentConflicts": 0,
            "duplicateFinalGames": 0}


def protocol_metadata(records, prior, integrity):
    return {"schema": 1, "createdUtc": datetime.now(UTC).isoformat(), "seed": 7,
            "priorArchives": prior, "pretrainingFirstAllowedUtc": CUTOFF.isoformat(),
            "selection": "per-opponent minimum validation NLL; final evaluated once after freeze",
            "evaluation": "Fresh retrospective holdouts. Returning-player final games can predate later inspected development games.",
            "developmentReuse": "Previously inspected games may appear in training and validation, but never in final holdouts.",
            "integrity": integrity, "cohorts": records}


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
