"""Retrieval evaluation for the opening corpus.

eval/rag_golden.jsonl: 30 hand-written queries (synthetic), each labelled with
the move sequence its answer is about. A passage is relevant when it is about
exactly that sequence (Wikibooks page or Lichess table row). Half the queries
name the opening; half are vague ("plans?") and rely on the board.

    uv run python -m skewer_assistant.rag_eval

Reports recall@5 and MRR@10 per ranker and for the fused ranking.
"""

from __future__ import annotations

import argparse
import json

import chess

from .rag import OpeningIndex

CONFIGS = {
    "bm25": (("bm25",), 1.0),
    "dense (LSA)": (("dense",), 1.0),
    "bm25 + dense": (("bm25", "dense"), 1.0),
    "position only": (("position",), 1.0),
    "hybrid, plain RRF": (("position", "bm25", "dense"), 1.0),
    "hybrid, position x2": (("position", "bm25", "dense"), 2.0),
    "hybrid, position x3": (("position", "bm25", "dense"), 3.0),
}


def run(golden: str, corpus: str | None = None) -> dict:
    index = OpeningIndex.load(corpus) if corpus else OpeningIndex.load()
    with open(golden) as f:
        rows = [json.loads(line) for line in f]
    out = {}
    for name, (rankers, weight) in CONFIGS.items():
        stats = {"all": [], "named": [], "board": []}
        for r in rows:
            fen = None
            if r["boardMoves"]:
                b = chess.Board()
                for m in r["boardMoves"]:
                    b.push_san(m)
                fen = b.fen()
            hits = index.search(r["query"], fen=fen, k=10, rankers=rankers, position_weight=weight)
            rel = [i for i, h in enumerate(hits) if h.doc.get("moves") == r["target"]]
            rr = 1 / (rel[0] + 1) if rel else 0.0
            rec = 1.0 if rel and rel[0] < 5 else 0.0
            stats["all"].append((rec, rr))
            stats["board" if r["boardMoves"] else "named"].append((rec, rr))
        out[name] = {k: {"recall@5": round(sum(x for x, _ in v) / len(v), 3), "mrr@10": round(sum(y for _, y in v) / len(v), 3)}
                     for k, v in stats.items() if v}
    return {"queries": len(rows), "passages": len(index.docs), "results": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="eval/rag_golden.jsonl")
    ap.add_argument("--corpus", default=None)
    a = ap.parse_args()
    res = run(a.golden, a.corpus)
    print(f"{res['queries']} queries over {res['passages']} passages")
    print(f"{'ranker':22} {'all R@5':>8} {'all MRR':>8} {'named R@5':>10} {'board R@5':>10}")
    for name, r in res["results"].items():
        print(f"{name:22} {r['all']['recall@5']:>8} {r['all']['mrr@10']:>8} {r['named']['recall@5']:>10} {r['board']['recall@5']:>10}")


if __name__ == "__main__":
    main()
