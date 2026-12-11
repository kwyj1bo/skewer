import pytest
from fastapi.testclient import TestClient

from skewer_assistant.agent import Assistant
from skewer_assistant.app import build
from skewer_assistant.llm import FakeLLM, Reply
from skewer_assistant.prep import PrepService, Section, write_section
from skewer_assistant.store import MemoryThreads


def test_plan_needs_no_model_and_approval_writes_only_kept_sections(toolbox):
    class Counting(FakeLLM):
        calls = 0

        def complete(self, system, messages, tools):
            Counting.calls += 1
            return super().complete(system, messages, tools)

    svc = PrepService(Counting(), toolbox)
    p = svc.create("s1", "white", "opp")
    assert Counting.calls == 0 and p.status == "awaiting_approval"
    keys = [s.key for s in p.sections]
    assert keys[0] == "openings" and "tactics" in keys and "practice" not in keys  # their mistakes in the fixture are as White
    done = svc.approve(p.id, ["openings"])
    assert Counting.calls == 1 and done.status == "done"
    doc = done.to_dict()["document"]
    assert "Sicilian Defense" in doc and "Tactics" not in doc
    with pytest.raises(ValueError, match="already done"):
        svc.approve(p.id, ["openings"])


def test_practice_section_when_they_have_the_other_colour(toolbox):
    p = PrepService(FakeLLM(), toolbox).create("s1", "black", "opp")
    practice = next(s for s in p.sections if s.key == "practice")
    assert practice.data["positions"][0]["played"] == "Qd2"


def test_writer_moves_are_validated():
    class Inventor:
        name = "inventor"

        def complete(self, system, messages, tools):
            return Reply([{"type": "text", "text": "Answer 1.e4 with Qxh7 at once."}], "end_turn", {}, "inventor")

    s = write_section(Inventor(), Section("openings", "t", "g", {"openings": []}))
    assert s.verified is False and s.unverified == ["Qxh7"]  # e4 is legal from the start, Qxh7 is not


def test_prep_http_flow(toolbox):
    app = build(threads=MemoryThreads(), assistant=Assistant(FakeLLM(), toolbox))
    with TestClient(app) as c:
        plan = c.post("/assistant/prep", json={"scoutId": "s1", "myColor": "white", "opponent": "opp"}).json()
        assert plan["status"] == "awaiting_approval" and plan["document"] is None
        assert c.post("/assistant/prep", json={"scoutId": "s1", "myColor": "green"}).status_code == 422
        done = c.post(f"/assistant/prep/{plan['id']}/approve", json={"keep": [s["key"] for s in plan["sections"]]}).json()
        assert done["status"] == "done" and done["document"].startswith("# Preparation: opp")
        assert c.get(f"/assistant/prep/{plan['id']}").json()["status"] == "done"
        assert c.post(f"/assistant/prep/{plan['id']}/approve", json={"keep": ["openings"]}).status_code == 409
