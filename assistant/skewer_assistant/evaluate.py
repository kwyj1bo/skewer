"""Golden-set evaluation of the assistant.

eval/golden.jsonl holds 25 hand-written questions (synthetic, written for
this eval) with the expected route, the tools a correct answer needs and
facts the answer must mention. The Skewer API is replaced by fixed
responses (tests/conftest.py), so scores depend only on the assistant.

    uv run python -m skewer_assistant.evaluate              # fake model unless Anthropic credentials are set
    SKEWER_LLM=anthropic uv run python -m skewer_assistant.evaluate --out eval/results-claude.json

Metrics: route accuracy; tool recall (expected tools that were called);
answer recall (required facts present); move validity (answers whose named
moves all pass the validator); steps, latency and tokens per question.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
from conftest import NoModels, api_handler  # noqa: E402

from .agent import Assistant  # noqa: E402
from .llm import from_env  # noqa: E402
from .tools import Context, Toolbox  # noqa: E402


def run(path: str) -> dict:
    llm = from_env()
    assistant = Assistant(llm, Toolbox("http://api.test", NoModels(), transport=httpx.MockTransport(api_handler)))
    rows = [json.loads(line) for line in open(path)]
    results = []
    for row in rows:
        c = row["context"]
        ctx = Context(fen=c["fen"], scout_id=c.get("scoutId"), player_id=c.get("playerId"), username=c.get("username"),
                      time_class=c.get("timeClass"), rating=c.get("rating"))
        t0 = time.perf_counter()
        events = list(assistant.ask(row["question"], ctx, []))
        ms = (time.perf_counter() - t0) * 1000
        route = next(e.data["action"] for e in events if e.type == "route")
        called = {e.data["name"] for e in events if e.type == "tool_call"}
        answer = next((e.data for e in events if e.type == "answer"), {"text": "", "verified": False})
        text = answer["text"].lower()
        results.append({
            "category": row["category"], "question": row["question"], "routeOk": route == row["route"],
            "toolRecall": (len(set(row["tools"]) & called) / len(row["tools"])) if row["tools"] else None,
            "answerRecall": (sum(s.lower() in text for s in row["mustInclude"]) / len(row["mustInclude"])) if row["mustInclude"] else None,
            "movesValid": bool(answer.get("verified")), "steps": answer.get("steps", 0), "ms": round(ms),
            "tokens": answer.get("usage", {}), "called": sorted(called), "answer": answer["text"][:300],
        })

    def mean(key):
        vals = [r[key] for r in results if r[key] is not None]
        return round(statistics.mean(vals), 3) if vals else None

    llm_rows = [r for r in results if r["steps"]]
    summary = {
        "model": llm.name, "questions": len(results), "routeAccuracy": mean("routeOk"), "toolRecall": mean("toolRecall"),
        "answerRecall": mean("answerRecall"), "movesValid": mean("movesValid"),
        "meanSteps": round(statistics.mean(r["steps"] for r in llm_rows), 2) if llm_rows else 0,
        "p50ms": round(statistics.median(r["ms"] for r in results)), "maxMs": max(r["ms"] for r in results),
        "inputTokens": sum(r["tokens"].get("input", 0) for r in results), "outputTokens": sum(r["tokens"].get("output", 0) for r in results),
        "cacheReadTokens": sum(r["tokens"].get("cacheRead", 0) for r in results),
    }
    return {"summary": summary, "results": results}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="eval/golden.jsonl")
    ap.add_argument("--out", default=None)
    ap.add_argument("--min-route", type=float, default=0.0, help="fail if route accuracy is below this")
    ap.add_argument("--min-tools", type=float, default=0.0, help="fail if tool recall is below this")
    a = ap.parse_args()
    out = run(a.golden)
    print(json.dumps(out["summary"], indent=2))
    for r in out["results"]:
        flag = "ok " if r["routeOk"] and (r["toolRecall"] in (None, 1.0)) and (r["answerRecall"] in (None, 1.0)) else "MISS"
        print(f"  {flag} [{r['category']}] {r['question']}  tools={r['called']}")
    if a.out:
        with open(a.out, "w") as f:
            json.dump(out, f, indent=2)
    s = out["summary"]
    if s["routeAccuracy"] < a.min_route or (s["toolRecall"] or 0) < a.min_tools:
        sys.exit(1)


if __name__ == "__main__":
    main()
