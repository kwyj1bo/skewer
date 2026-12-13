import asyncio
import json

import httpx

from skewer_assistant.mcp_server import build
from skewer_assistant.tools import Toolbox

from .conftest import NoModels, api_handler


def test_mcp_tools_are_read_only_and_work():
    server = build(Toolbox("http://api.test", NoModels(), transport=httpx.MockTransport(api_handler)))

    async def go():
        tools = await server.list_tools()
        names = {t.name for t in tools}
        assert {"find_player", "scout_report", "position_facts", "engine_eval", "opponent_moves"} <= names
        assert all(t.annotations and t.annotations.read_only_hint for t in tools)
        out = await server.call_tool("position_facts", {"fen": "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"})
        return out

    out = asyncio.run(go())
    text = json.dumps(out, default=lambda o: getattr(o, "__dict__", str(o)))
    assert "Qxf7#" in text
