"""Skewer as an MCP server: any MCP client (Claude Desktop, an IDE) can look up
a scouted opponent, read their report and ask the chess tools about a
position. Same tools as the in-app assistant, all read-only.

    uv run python -m skewer_assistant.mcp_server            # stdio, for local clients

Client config (e.g. Claude Desktop):
    {"mcpServers": {"skewer": {"command": "uv", "args": ["--directory", "/path/to/skewer/assistant",
                                "run", "python", "-m", "skewer_assistant.mcp_server"]}}}

Safety: every tool is read-only and annotated so; nothing here starts a scout
or trains a bot (those cost compute and stay in the web app). Tool results
are data from Skewer's database and Stockfish, not instructions.
"""

from __future__ import annotations

import os
from urllib.parse import quote

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .human import HumanModels
from .tools import Context, Toolbox, ToolError

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def build(toolbox: Toolbox | None = None) -> MCPServer:
    api = os.environ.get("SKEWER_API_URL", "http://127.0.0.1:8088")
    tb = toolbox or Toolbox(api, HumanModels(os.environ.get("MODELS_DIR", os.path.join(os.path.dirname(__file__), "../../../apps/web/public/models"))),
                            dsn=os.environ.get("DATABASE_URL"))
    server = MCPServer("skewer", instructions=(
        "Skewer scouts chess opponents from their Lichess or Chess.com games. Start with find_player to get the player "
        "and their latest scout id, then read the report or ask about positions. Positions are FEN strings."))

    def call(name: str, args: dict, ctx: Context) -> dict:
        try:
            out = tb.run(name, args, ctx)
        except ToolError as e:
            return {"error": str(e)}
        out.pop("_ms", None)
        return out

    @server.tool(annotations=READ_ONLY)
    def find_player(platform: str, username: str) -> dict:
        """Looks up a scouted player. platform is 'lichess' or 'chesscom'. Returns their id, ratings and latest scout id."""
        if platform not in ("lichess", "chesscom"):
            return {"error": "platform must be lichess or chesscom"}
        try:
            r = tb._http.get(f"/api/players/{platform}/{quote(username, safe='')}")
        except httpx.HTTPError:
            return {"error": "Skewer is unreachable"}
        if r.status_code == 404:
            return {"error": "not scouted yet: scout them in the Skewer web app first"}
        r.raise_for_status()
        return r.json()

    @server.tool(annotations=READ_ONLY)
    def scout_report(scout_id: str, section: str = "summary") -> dict:
        """A section of a scouting report: summary, openings, mistakes, patterns, priorities or phases."""
        return call("scout_report", {"section": section}, Context(scout_id=scout_id))

    @server.tool(annotations=READ_ONLY)
    def opponent_moves(player_id: int, fen: str, time_class: str | None = None) -> dict:
        """What the player actually played in this exact position, with counts and their score after each move."""
        return call("opponent_moves", {"fen": fen}, Context(fen=fen, player_id=player_id, time_class=time_class))

    @server.tool(annotations=READ_ONLY)
    def position_facts(fen: str) -> dict:
        """Exact facts about a position: material, checks, captures, mate in one, hanging pieces."""
        return call("position_facts", {"fen": fen}, Context(fen=fen))

    @server.tool(annotations=READ_ONLY)
    def engine_eval(fen: str, lines: int = 3) -> dict:
        """Stockfish's best lines; scores in pawns from White's point of view."""
        return call("engine_eval", {"fen": fen, "lines": lines}, Context(fen=fen))

    @server.tool(annotations=READ_ONLY)
    def human_eval(fen: str, rating: int) -> dict:
        """How players of this (Lichess) rating see the position: their win/draw/loss chances and likely moves."""
        return call("human_eval", {"fen": fen, "rating": rating}, Context(fen=fen))

    @server.tool(annotations=READ_ONLY)
    def opening_knowledge(query: str, fen: str | None = None) -> dict:
        """Opening references (Wikibooks, Lichess openings table) for a query and/or position, with sources."""
        return call("opening_knowledge", {"query": query, "fen": fen}, Context(fen=fen or Context().fen))

    return server


def main() -> None:
    build().run("stdio")


if __name__ == "__main__":
    main()
