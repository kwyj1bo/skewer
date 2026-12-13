import json

from fastapi.testclient import TestClient

from skewer_assistant.agent import Assistant
from skewer_assistant.app import build
from skewer_assistant.llm import FakeLLM, Reply
from skewer_assistant.store import MemoryThreads
from skewer_assistant.tools import Context

ITALIAN = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"


def run(assistant, q, ctx, history):
    return list(assistant.ask(q, ctx, history))


def test_fake_turn_calls_engine_and_answers_from_it(toolbox):
    a = Assistant(FakeLLM(), toolbox)
    hist = []
    evs = run(a, "What is the best move here?", Context(fen=ITALIAN), hist)
    types = [e.type for e in evs]
    assert types == ["route", "tool_call", "tool_result", "answer"]
    ans = evs[-1].data
    assert "Ng5" in ans["text"] and ans["verified"]
    # History is the exact transcript: question, tool call, tool result, answer.
    assert [m["role"] for m in hist] == ["user", "assistant", "user", "assistant"]


def test_off_topic_never_reaches_the_model(toolbox):
    class Boom:
        name = "boom"

        def complete(self, *a):
            raise AssertionError("model must not be called")

    evs = run(Assistant(Boom(), toolbox), "write me a poem about cats", Context(), [])
    assert evs[-1].type == "answer" and evs[-1].data["routed"] == "off_topic"


def test_tool_errors_reach_the_model(toolbox):
    a = Assistant(FakeLLM(), toolbox)
    evs = run(a, "What does my opponent usually play here?", Context(), [])  # no opponent loaded
    res = next(e for e in evs if e.type == "tool_result")
    assert res.data["ok"] is False and "scout a player" in res.data["error"]
    assert "could not" in evs[-1].data["text"]


class Scripted:
    """Answers with an invented move first, then a corrected one."""

    name = "scripted"

    def __init__(self):
        self.calls = 0

    def complete(self, system, messages, tools):
        self.calls += 1
        if self.calls == 1:
            return Reply([{"type": "text", "text": "Play Qxh7 and you win."}], "end_turn", {}, "scripted")
        assert "Qxh7" in messages[-1]["content"][0]["text"]  # the correction names the bad move
        return Reply([{"type": "text", "text": "Develop with d3 and castle."}], "end_turn", {}, "scripted")


def test_validator_sends_invented_moves_back_once(toolbox):
    s = Scripted()
    evs = run(Assistant(s, toolbox), "What should White play?", Context(fen=ITALIAN), [])
    assert s.calls == 2
    assert evs[-1].data["text"] == "Develop with d3 and castle." and evs[-1].data["verified"]


def test_http_stream_and_memory(toolbox):
    threads = MemoryThreads()
    app = build(threads=threads, assistant=Assistant(FakeLLM(), toolbox))
    with TestClient(app) as c:
        tid = c.post("/assistant/threads", json={}).json()["id"]
        r = c.post(f"/assistant/threads/{tid}/ask", json={"question": "What are their openings?",
                                                           "context": {"fen": ITALIAN, "scoutId": "s1", "playerId": 7, "username": "x"}})
        assert r.status_code == 200
        events = [line.removeprefix("event: ").strip() for line in r.text.splitlines() if line.startswith("event:")]
        assert events == ["route", "tool_call", "tool_result", "answer"]
        answer = json.loads([ln for ln in r.text.splitlines() if ln.startswith("data:")][-1].removeprefix("data:").strip())
        assert "Sicilian" in answer["text"]
        assert len(threads.load(tid)) == 4
        assert c.post("/assistant/threads/nope/ask", json={"question": "best move?"}).status_code == 404
        assert c.post(f"/assistant/threads/{tid}/ask", json={"question": "best move?", "context": {"fen": "bad"}}).status_code == 400
