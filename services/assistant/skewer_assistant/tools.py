"""Tools the assistant can call. Each one is exact (python-chess, Stockfish,
the human-move network, the scout database); the LLM only chooses which to
call and explains the results.

Schemas are strict (additionalProperties false, every field required), so a
tool never runs with made-up arguments.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

import chess
import httpx

from . import facts, sql
from .human import HumanModels


def _schema(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required if required is not None else list(props),
            "additionalProperties": False}


FEN = {"type": "string", "description": "Position in FEN. Use the fen from the context unless the user gives another position."}

TOOLS: list[dict] = [
    {
        "name": "compare_last_move",
        "description": "Verify the last played move and compare engine evaluations before and after it, with exact resulting board facts. "
                       "Use this for why the last move was bad. Requires previousFen and lastMove in context. Scores are White's perspective.",
        "input_schema": _schema({}),
    },
    {
        "name": "position_facts",
        "description": "Exact facts about a position: side to move, material, checks, captures, mate in one, hanging pieces, "
                       "castling rights and every piece's square. Call this before saying anything about what is on the board.",
        "input_schema": _schema({"fen": FEN}),
    },
    {
        "name": "engine_eval",
        "description": "Stockfish evaluation of a position: the best lines with centipawn scores from White's point of view "
                       "(positive = White is better) or mate distances. Use it to say who is better and what the best moves are.",
        "input_schema": _schema({"fen": FEN, "lines": {"type": "integer", "description": "Number of lines, 1 to 5."}}),
    },
    {
        "name": "human_eval",
        "description": "How players of a given rating see a position: win/draw/loss chances for the side to move and the moves "
                       "they are most likely to play, from a network trained on real Lichess games. Use it for practical chances, "
                       "for 'what would they play here', and to compare the human view with the engine.",
        "input_schema": _schema({"fen": FEN, "rating": {"type": "integer", "description": "Lichess-equivalent rating."}}),
    },
    {
        "name": "play_moves",
        "description": "Plays a sequence of moves (SAN like Nf3, or UCI like g1f3) from a position and returns the resulting FEN. "
                       "Fails at the first illegal move and lists the legal ones. Use it to check a line before you mention it.",
        "input_schema": _schema({"fen": FEN, "moves": {"type": "array", "items": {"type": "string"}}}),
    },
    {
        "name": "opponent_moves",
        "description": "What the scouted opponent actually played in this exact position in their games, with counts and their "
                       "score after each move. Use it for 'what does my opponent play here'.",
        "input_schema": _schema({"fen": FEN}),
    },
    {
        "name": "scout_report",
        "description": "A section of the scouting report on the opponent: summary (record, accuracy, clock, conversion), "
                       "openings (as White and Black), mistakes (their worst moves), patterns (tactics they miss or allow), "
                       "priorities (what to aim for and avoid), phases (mistakes by game phase).",
        "input_schema": _schema({"section": {"type": "string", "enum": ["summary", "openings", "mistakes", "patterns", "priorities", "phases"]}}),
    },
    {
        "name": "opening_knowledge",
        "description": "Searches opening references (Wikibooks Chess Opening Theory and the Lichess openings table) for the ideas, "
                       "plans and names behind an opening. Uses the board position as well as your query. Cite passages as [1], [2] "
                       "with their source when you use them.",
        "input_schema": _schema({"query": {"type": "string", "description": "What to look up, e.g. 'main ideas for Black'."}, "fen": FEN}),
    },
    {
        "name": "query_games",
        "description": "Runs one read-only SQL SELECT (Postgres) over the scouted opponent's own games, for questions the report "
                       "does not answer (e.g. score by opening as Black, blunders when short of time). Tables:" + sql.SCHEMA_DOC
                       + "Aggregate where you can; at most 200 rows come back.",
        "input_schema": _schema({"sql": {"type": "string"}}),
    },
    {
        "name": "similar_mistakes",
        "description": "The opponent's other mistakes in positions that look most similar to one of their mistakes "
                       "(nearest neighbours of the pattern network's embedding).",
        "input_schema": _schema({"gameId": {"type": "integer"}, "ply": {"type": "integer"}}),
    },
]
TOOL_NAMES = {t["name"] for t in TOOLS}


@dataclass
class Context:
    """What the page knows: the board position and the scouted opponent."""

    fen: str = chess.STARTING_FEN
    scout_id: str | None = None
    player_id: int | None = None
    username: str | None = None
    time_class: str | None = None
    rating: int | None = None
    previous_fen: str | None = None
    last_move: str | None = None

    def describe(self) -> str:
        d = {"fen": self.fen, "previousFen": self.previous_fen, "lastMove": self.last_move,
             "opponent": self.username, "timeClass": self.time_class, "opponentRating": self.rating,
             "scoutLoaded": self.scout_id is not None}
        return json.dumps({k: v for k, v in d.items() if v is not None}, sort_keys=True)


class ToolError(Exception):
    """A tool failed in a way the model should see and recover from."""


@dataclass
class Toolbox:
    api_url: str
    models: HumanModels
    openings: object | None = None  # rag.OpeningIndex; loaded lazily
    dsn: str | None = None  # Postgres, for query_games
    timeout: float = 15.0
    transport: httpx.BaseTransport | None = None  # tests inject a mock transport
    _http: httpx.Client = field(init=False)

    def __post_init__(self):
        self._http = httpx.Client(base_url=self.api_url, timeout=self.timeout, transport=self.transport)

    def run(self, name: str, args: dict[str, Any], ctx: Context) -> dict:
        if name not in TOOL_NAMES:
            raise ToolError(f"unknown tool {name}")
        t0 = time.perf_counter()
        try:
            out = getattr(self, "_" + name)(args, ctx)
        except ValueError as e:
            raise ToolError(str(e)) from e
        except httpx.HTTPStatusError as e:
            raise ToolError(f"{name}: the Skewer API answered {e.response.status_code}") from e
        except httpx.HTTPError as e:
            raise ToolError(f"{name}: the Skewer API is unreachable ({type(e).__name__})") from e
        out["_ms"] = round((time.perf_counter() - t0) * 1000)
        return out

    def _position_facts(self, a: dict, ctx: Context) -> dict:
        return facts.position_facts(a.get("fen") or ctx.fen)

    def _engine_eval(self, a: dict, ctx: Context) -> dict:
        board = facts.parse(a.get("fen") or ctx.fen)
        r = self._http.post("/api/analyse", json={"fen": board.fen(), "multiPv": max(1, min(5, int(a.get("lines") or 3))), "moveTimeMs": 600})
        r.raise_for_status()
        lines = r.json().get("lines", [])
        return {"fen": board.fen(), "perspective": "white", "lines": [
            {"move": ln["san"], "score": f"mate {ln['mate']}" if ln.get("mate") is not None else round(ln["cp"] / 100, 2),
             "line": " ".join(ln.get("pvSan", [])[:8]), "depth": ln.get("depth")} for ln in lines]}

    def _compare_last_move(self, a: dict, ctx: Context) -> dict:
        if ctx.previous_fen is None or ctx.last_move is None:
            raise ToolError("The previous position and last move are missing. Supply previousFen and lastMove.")
        played = facts.play_line(ctx.previous_fen, [ctx.last_move])
        if not played["ok"] or played["fen"] != facts.parse(ctx.fen).fen():
            raise ToolError("The last move does not produce the current position.")
        return {"played": played["played"][0], "perspective": "white",
                "before": self._engine_eval({"fen": ctx.previous_fen}, ctx),
                "after": self._engine_eval({"fen": ctx.fen}, ctx),
                "facts": facts.position_facts(ctx.fen)}

    def _human_eval(self, a: dict, ctx: Context) -> dict:
        board = facts.parse(a.get("fen") or ctx.fen)
        rating = int(a.get("rating") or ctx.rating or 1500)
        try:
            return self.models.evaluate(board, rating)
        except LookupError as e:
            raise ToolError(str(e)) from e

    def _play_moves(self, a: dict, ctx: Context) -> dict:
        return facts.play_line(a.get("fen") or ctx.fen, list(a.get("moves") or []))

    def _opponent_moves(self, a: dict, ctx: Context) -> dict:
        if ctx.player_id is None:
            raise ToolError("no opponent is loaded: scout a player first")
        board = facts.parse(a.get("fen") or ctx.fen)
        params = {"fen": board.fen()}
        if ctx.time_class:
            params["timeClass"] = ctx.time_class
        r = self._http.get(f"/api/players/{ctx.player_id}/moves", params=params)
        r.raise_for_status()
        body = r.json()
        return {"games": body.get("total", 0), "moves": [{"san": m["san"], "count": m["count"], "theirScore": round(m["score"], 2)}
                                                         for m in body.get("moves", [])[:8]]}

    def _report(self, ctx: Context) -> dict:
        if ctx.scout_id is None:
            raise ToolError("no scouting report is loaded: scout a player first")
        r = self._http.get(f"/api/scouts/{ctx.scout_id}")
        r.raise_for_status()
        rep = r.json().get("report")
        if not rep:
            raise ToolError("the report is not ready yet")
        return rep

    def _scout_report(self, a: dict, ctx: Context) -> dict:
        rep = self._report(ctx)
        section = a.get("section", "summary")
        if section == "summary":
            keys = ["timeClass", "gamesAnalysed", "overall", "asWhite", "asBlack", "avgOpponentRating", "accuracy", "clock", "conversion", "insights"]
            return {k: rep.get(k) for k in keys}
        if section == "openings":
            def trim(lines):
                return [{k: o.get(k) for k in ("family", "name", "eco", "record", "accuracy") if k in o} for o in (lines or [])[:8]]
            return {"asWhite": trim(rep.get("openingsAsWhite")), "asBlack": trim(rep.get("openingsAsBlack")), "repertoire": rep.get("repertoire")}
        if section == "mistakes":
            keys = ("gameId", "ply", "moveNumber", "played", "best", "judgement", "phase", "opening",
                    "winDrop", "evalBefore", "evalAfter", "fen", "playerColor", "clockSecs")
            return {"mistakes": [{k: m.get(k) for k in keys} for m in (rep.get("mistakes") or [])[:10]]}
        if section == "patterns":
            return {"patterns": rep.get("patterns") or "not computed yet"}
        if section == "priorities":
            return {"aimFor": rep.get("priorities"), "avoid": rep.get("avoid")}
        return {"phases": rep.get("phases")}

    def _opening_knowledge(self, a: dict, ctx: Context) -> dict:
        if self.openings is None:
            from .rag import OpeningIndex
            try:
                self.openings = OpeningIndex.load()
            except FileNotFoundError as e:
                raise ToolError("the opening references are not installed") from e
        hits = self.openings.search(a.get("query", ""), fen=a.get("fen") or ctx.fen, k=5)
        return {"passages": [{"n": i + 1, "title": h.doc["title"], "source": h.doc["source"], "url": h.doc["url"],
                              "text": h.doc["text"][:700]} for i, h in enumerate(hits)]}

    def _query_games(self, a: dict, ctx: Context) -> dict:
        if ctx.player_id is None:
            raise ToolError("no opponent is loaded: scout a player first")
        if not self.dsn:
            raise ToolError("game queries are not available here")
        import psycopg
        try:
            with psycopg.connect(self.dsn, connect_timeout=5) as conn:
                return sql.run(conn, ctx.player_id, a.get("sql", ""))
        except sql.SQLRejected as e:
            raise ToolError(str(e)) from e
        except psycopg.OperationalError as e:
            raise ToolError("the game database is unreachable") from e

    def _similar_mistakes(self, a: dict, ctx: Context) -> dict:
        r = self._http.get(f"/api/mistakes/{int(a['gameId'])}/{int(a['ply'])}/similar")
        r.raise_for_status()
        return {"similar": [{k: s.get(k) for k in ("gameId", "ply", "played", "best", "judgement", "similarity", "missed", "fen")}
                            for s in r.json().get("similar", [])]}
