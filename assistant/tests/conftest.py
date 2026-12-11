import json

import httpx
import pytest

from skewer_assistant.human import HumanModels
from skewer_assistant.tools import Toolbox

REPORT = {
    "timeClass": "blitz", "gamesAnalysed": 40, "overall": {"games": 40, "wins": 20, "draws": 4, "losses": 16},
    "asWhite": {}, "asBlack": {}, "avgOpponentRating": 1600, "accuracy": 81.5, "conversion": {}, "insights": ["Struggles in endgames."],
    "openingsAsWhite": [{"family": "Italian Game", "name": "Italian Game", "eco": "C50", "record": {"games": 12}}],
    "openingsAsBlack": [{"family": "Sicilian Defense", "name": "Sicilian Defense", "eco": "B20", "record": {"games": 15}}],
    "repertoire": {}, "phases": [], "avoid": [],
    "priorities": [{"youPlay": "white", "line": "Sicilian Defense", "games": 15, "oppScore": 0.3, "confidence": "medium",
                    "reason": "Steer into endgames: they score 30% here"}],
    "mistakes": [{"gameId": 1, "ply": 21, "moveNumber": "11.", "played": "Qd2", "best": "Nd5", "judgement": "blunder", "phase": "middlegame",
                  "fen": "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4", "playerColor": "white"}],
    "clock": {"movesWithClock": 900, "movesUnderPressure": 80, "errorRateUnderPressure": 0.12, "errorRateNormal": 0.04,
              "gamesInTimeTrouble": 9, "lossesOnTime": 3},
    "patterns": {"headline": ["Most often misses forks (5 of 20 mistakes)."], "mistakes": 20, "missed": [], "allowed": [], "clusters": []},
}


def api_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/api/analyse":
        body = json.loads(request.content)
        if body["fen"].startswith("r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3"):
            return httpx.Response(200, json={"lines": [
                {"move": "f3g5", "san": "Ng5", "cp": 45, "pv": ["f3g5"], "pvSan": ["Ng5", "d5", "exd5"], "depth": 18},
                {"move": "d2d3", "san": "d3", "cp": 30, "pv": ["d2d3"], "pvSan": ["d3"], "depth": 18}]})
        return httpx.Response(200, json={"lines": [{"move": "e2e4", "san": "e4", "cp": 30, "pv": ["e2e4"], "pvSan": ["e4", "e5"], "depth": 18}]})
    if path.startswith("/api/players/") and path.endswith("/moves"):
        return httpx.Response(200, json={"total": 9, "moves": [{"uci": "c7c5", "san": "c5", "count": 7, "score": 0.57},
                                                                {"uci": "e7e5", "san": "e5", "count": 2, "score": 0.25}]})
    if path.startswith("/api/scouts/"):
        return httpx.Response(200, json={"id": path.rsplit("/", 1)[1], "status": "done", "report": REPORT})
    if path.startswith("/api/mistakes/"):
        return httpx.Response(200, json={"similar": []})
    return httpx.Response(404, json={"error": "not found"})


class NoModels(HumanModels):
    def __init__(self):
        super().__init__("/nonexistent")


@pytest.fixture
def toolbox():
    return Toolbox("http://api.test", NoModels(), transport=httpx.MockTransport(api_handler))
