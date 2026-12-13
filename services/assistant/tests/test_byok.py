"""Request-scoped credentials never enter conversation state."""

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import chess
import pytest
from fastapi.testclient import TestClient

from skewer_assistant.agent import MAX_STEPS, Assistant
from skewer_assistant.app import build
from skewer_assistant.llm import AnthropicLLM, FakeLLM
from skewer_assistant.store import MemoryThreads

KEY = "sk-ant-" + "a" * 32


@pytest.fixture
def sdk(monkeypatch):
    clients = []

    class Client:
        def __init__(self, **options):
            self.options = options
            self.calls = []
            self.closed = False
            self.messages = self
            clients.append(self)

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                content=[SimpleNamespace(to_dict=lambda: {"type": "text", "text": "Consider piece safety."})],
                stop_reason="end_turn", model=kwargs["model"], _request_id="test",
                usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0),
            )

        def close(self):
            self.closed = True

    monkeypatch.setattr("anthropic.Anthropic", Client)
    return clients


def test_isolation_and_server_key(toolbox, sdk, caplog):
    server = AnthropicLLM()
    assistant = Assistant(server, toolbox)
    threads = MemoryThreads()
    with TestClient(build(threads, assistant)) as client:
        ids = [client.post("/assistant/threads", json={}).json()["id"] for _ in range(3)]

        def ask(pair):
            tid, key = pair
            return client.post(f"/assistant/threads/{tid}/ask", json={"question": "Why was my move bad?"},
                               headers={"x-assistant-api-key": key})

        keys = [KEY, "sk-ant-" + "b" * 32]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(ask, zip(ids, keys, strict=False)))
        responses.append(client.post(f"/assistant/threads/{ids[2]}/ask", json={"question": "Why was my move bad?"}))
        assert all(r.status_code == 200 and "event: answer" in r.text for r in responses)
        assert assistant.llm is server
        assert "api_key" not in sdk[0].options and len(sdk[0].calls) == 1
        assert {c.options["api_key"] for c in sdk[1:]} == set(keys)
        assert all(c.closed and c.options["base_url"] == "https://api.anthropic.com" for c in sdk[1:])
        assert all(c.options["open_telemetry"] is False for c in sdk[1:])
        for key in keys:
            assert key not in json.dumps([threads.load(tid) for tid in ids]) + caplog.text + str([r.text for r in responses])
        assert all(set(c.calls[0]) == {"model", "max_tokens", "system", "tools", "messages"} for c in sdk)


@pytest.mark.parametrize("key", ["", "wrong", "sk-ant-short", KEY + " ", "sk-ant-" + "a" * 250])
def test_invalid_credentials(toolbox, sdk, key):
    threads = MemoryThreads()
    with TestClient(build(threads, Assistant(FakeLLM(), toolbox))) as client:
        tid = client.post("/assistant/threads", json={}).json()["id"]
        response = client.post(f"/assistant/threads/{tid}/ask", json={"question": "best move?"}, headers={"x-assistant-api-key": key})
        assert response.status_code == 400
        assert response.json() == {"detail": "Invalid x-assistant-api-key header."}
        assert threads.load(tid) == [] and sdk == []


def test_provider_error_is_sanitized(toolbox, sdk, monkeypatch, caplog):
    def fail(self, **kwargs):
        raise RuntimeError(KEY)

    # Install after obtaining the fake class through a disposable client.
    disposable = AnthropicLLM()
    monkeypatch.setattr(type(disposable.client), "create", fail)
    threads = MemoryThreads()
    with TestClient(build(threads, Assistant(FakeLLM(), toolbox))) as client:
        tid = client.post("/assistant/threads", json={}).json()["id"]
        response = client.post(f"/assistant/threads/{tid}/ask", json={"question": "best move?"}, headers={"x-assistant-api-key": KEY})
        assert "event: error" in response.text
        assert KEY not in response.text + caplog.text + json.dumps(threads.load(tid))
        assert sdk[-1].closed


def test_request_cap(toolbox, sdk):
    with TestClient(build(assistant=Assistant(FakeLLM(), toolbox))) as client:
        tid = client.post("/assistant/threads", json={}).json()["id"]
        for _ in range(5):
            assert client.post(f"/assistant/threads/{tid}/ask", json={"question": "best move?"},
                               headers={"x-assistant-api-key": KEY}).status_code == 200
        assert client.post(f"/assistant/threads/{tid}/ask", json={"question": "best move?"},
                           headers={"x-assistant-api-key": KEY}).status_code == 429
        assert len(sdk) == 5


def test_previous_move_context(toolbox, sdk):
    board = chess.Board()
    board.push_san("e4")
    with TestClient(build(assistant=Assistant(FakeLLM(), toolbox))) as client:
        tid = client.post("/assistant/threads", json={}).json()["id"]
        context = {"fen": board.fen(), "previousFen": chess.STARTING_FEN, "lastMove": "e4"}
        response = client.post(f"/assistant/threads/{tid}/ask", json={"question": "Why was my move bad?", "context": context},
                               headers={"x-assistant-api-key": KEY})
        assert "event: answer" in response.text
        text = sdk[0].calls[0]["messages"][0]["content"][0]["text"]
        assert '"previousFen"' in text and '"lastMove": "e4"' in text
        context["lastMove"] = "e5"
        assert client.post(f"/assistant/threads/{tid}/ask", json={"question": "why bad?", "context": context}).status_code == 400


def test_tool_loop_is_capped(toolbox, sdk, monkeypatch):
    disposable = AnthropicLLM()

    def repeat(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(to_dict=lambda: {"type": "tool_use", "id": str(len(self.calls)),
                                                      "name": "position_facts", "input": {}})],
            stop_reason="tool_use", model="test", _request_id="test",
            usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0),
        )

    monkeypatch.setattr(type(disposable.client), "create", repeat)
    with TestClient(build(assistant=Assistant(FakeLLM(), toolbox))) as client:
        tid = client.post("/assistant/threads", json={}).json()["id"]
        response = client.post(f"/assistant/threads/{tid}/ask", json={"question": "best move?"},
                               headers={"x-assistant-api-key": KEY})
        assert '"routed": "step_cap"' in response.text
        assert len(sdk[-1].calls) == MAX_STEPS and sdk[-1].closed


def test_real_sdk_ignores_server_credentials_and_endpoint(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "server-secret")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "server-token")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://untrusted.invalid")
    llm = AnthropicLLM(api_key=KEY)
    try:
        assert llm.client.api_key == KEY
        assert llm.client.auth_token is None
        assert str(llm.client.base_url) == "https://api.anthropic.com"
    finally:
        llm.close()


def test_model_override(toolbox, sdk):
    with TestClient(build(assistant=Assistant(FakeLLM(), toolbox))) as client:
        tid = client.post("/assistant/threads", json={}).json()["id"]
        url = f"/assistant/threads/{tid}/ask"
        body = {"question": "best move?"}
        headers = {"x-assistant-api-key": KEY, "x-assistant-model": "claude-sonnet-4-6"}
        assert client.post(url, json=body, headers=headers).status_code == 200
        assert sdk[0].calls[0]["model"] == "claude-sonnet-4-6"
        headers["x-assistant-model"] = "https://untrusted.invalid"
        assert client.post(url, json=body, headers=headers).status_code == 400
        assert client.post(url, json=body, headers={"x-assistant-model": "claude-sonnet-4-6"}).status_code == 400
        assert len(sdk) == 1


def test_comparison_tool_verifies_both_positions(toolbox):
    board = chess.Board()
    board.push_uci("e2e4")
    positions = []
    import httpx

    from skewer_assistant.tools import Context

    def evaluate(request):
        positions.append(json.loads(request.content)["fen"])
        return httpx.Response(200, json={"lines": [{"san": "e4" if len(positions) == 1 else "e5",
                                                   "cp": 30 if len(positions) == 1 else -50}]})

    toolbox._http = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(evaluate))
    result = toolbox.run("compare_last_move", {}, Context(fen=board.fen(), previous_fen=chess.STARTING_FEN, last_move="e2e4"))
    assert positions == [chess.STARTING_FEN, board.fen()]
    assert result["played"] == "e4" and result["perspective"] == "white"
    assert result["before"]["lines"][0]["score"] == 0.3
    assert result["after"]["lines"][0]["score"] == -0.5


def test_duplicate_key_and_question_size_rejected(toolbox, sdk):
    with TestClient(build(assistant=Assistant(FakeLLM(), toolbox))) as client:
        tid = client.post("/assistant/threads", json={}).json()["id"]
        url = f"/assistant/threads/{tid}/ask"
        response = client.post(url, json={"question": "best move?"},
                               headers=[("x-assistant-api-key", KEY), ("x-assistant-api-key", KEY)])
        assert response.status_code == 400
        response = client.post(url, json={"question": "x" * 4001}, headers={"x-assistant-api-key": KEY})
        assert response.status_code == 422
        assert sdk == []


@pytest.mark.parametrize("question", ["Why was the last move good or bad?", "Why was my move bad?", "Explain this move"])
def test_last_move_comparison_runs_before_model(toolbox, monkeypatch, question):
    from skewer_assistant.tools import Context

    board = chess.Board()
    board.push_uci("e2e4")
    evaluated = []

    def evaluate(args, ctx):
        evaluated.append(args["fen"])
        return {"fen": args["fen"], "lines": [{"move": "d4" if len(evaluated) == 1 else "e5",
                                               "score": 0.3 if len(evaluated) == 1 else -0.5}]}

    monkeypatch.setattr(toolbox, "_engine_eval", evaluate)

    class GroundedFake(FakeLLM):
        def complete(self, system, messages, tools):
            assert len(evaluated) == 2
            assert messages[-1]["content"][0]["type"] == "tool_result"
            assert all(t["name"] != "compare_last_move" for t in tools)
            return super().complete(system, messages, tools)

    events = list(Assistant(GroundedFake(), toolbox).ask(
        question, Context(fen=board.fen(), previous_fen=chess.STARTING_FEN, last_move="e2e4"), []))
    assert evaluated == [chess.STARTING_FEN, board.fen()]
    assert [e.data["name"] for e in events if e.type == "tool_call"] == ["compare_last_move"]
    answer = events[-1].data
    assert answer["verified"] and "The move was e4" in answer["text"]
    assert "You played" not in answer["text"]
    assert "preferred d4" in answer["text"] and "0.3 to -0.5" in answer["text"] and "reply is e5" in answer["text"]


def test_health_exposes_fake_mode(toolbox):
    with TestClient(build(assistant=Assistant(FakeLLM(), toolbox))) as client:
        health = client.get("/assistant/healthz").json()
        assert health["llm"] == "fake" and health["fake"] is True


def test_stable_sdk_serializes_messages_without_beta_fields():
    import anthropic
    import httpx2

    from skewer_assistant.tools import TOOLS

    requests = []

    def respond(request):
        requests.append(request)
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-sonnet-4-6",
            "content": [{"type": "text", "text": "Consider piece safety."}], "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5},
        })

    llm = AnthropicLLM(api_key=KEY, model="claude-sonnet-4-6")
    llm.close()
    llm.client = anthropic.Anthropic(api_key=KEY, base_url="https://api.anthropic.com", open_telemetry=False,
                                    http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(respond)))
    try:
        reply = llm.complete("Chess only.", [{"role": "user", "content": "Explain this position."}], TOOLS)
    finally:
        llm.close()
    assert reply.content == [{"type": "text", "text": "Consider piece safety."}]
    assert requests[0].url.path == "/v1/messages"
    assert requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert "anthropic-beta" not in requests[0].headers
    assert set(json.loads(requests[0].content)) == {"model", "max_tokens", "system", "messages", "tools"}


def test_model_cannot_repeat_autocomparison(toolbox, monkeypatch):
    from skewer_assistant.llm import Reply
    from skewer_assistant.tools import Context

    board = chess.Board()
    board.push_uci("e2e4")
    calls = []
    original = toolbox.run

    def run(name, args, ctx):
        calls.append(name)
        return original(name, args, ctx)

    monkeypatch.setattr(toolbox, "run", run)

    class Repeating:
        name = "test"

        def complete(self, system, messages, tools):
            return Reply([{"type": "tool_use", "id": str(len(messages)), "name": "compare_last_move", "input": {}}], "tool_use")

    events = list(Assistant(Repeating(), toolbox).ask(
        "Why was my move bad?", Context(fen=board.fen(), previous_fen=chess.STARTING_FEN, last_move="e2e4"), []))
    assert calls == ["compare_last_move"]
    assert events[-1].data["routed"] == "step_cap"
