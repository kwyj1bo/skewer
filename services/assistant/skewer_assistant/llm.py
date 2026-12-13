"""LLM backends behind one small interface.

AnthropicLLM calls Claude with the official SDK. FakeLLM is deterministic
and needs no key: it picks tools by keywords and writes the answer from the
tool results. Tests, CI and the golden-set eval run on it when no
credentials are configured, so the whole pipeline (routing, tools,
validation, memory, streaming) is exercised without network access.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Protocol

log = logging.getLogger("skewer.assistant.llm")


@dataclass
class Reply:
    content: list[dict]  # content blocks as plain dicts, appended to history unchanged
    stop_reason: str
    usage: dict = field(default_factory=dict)
    model: str = ""


class LLM(Protocol):
    name: str

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Reply: ...


class LLMUnavailable(Exception):
    """The provider failed after the SDK's own retries."""


class AnthropicLLM:
    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", max_tokens: int = 8000, timeout: float = 60.0,
                 *, api_key: str | None = None):
        import anthropic

        self._anthropic = anthropic
        options = {"api_key": api_key, "base_url": "https://api.anthropic.com", "open_telemetry": False} if api_key is not None else {}
        self.client = anthropic.Anthropic(timeout=timeout, max_retries=2, **options)
        self.model, self.effort, self.max_tokens = model, effort, max_tokens
        self.name = model

    def close(self) -> None:
        self.client.close()

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        a = self._anthropic
        try:
            r = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                tools=tools,
                messages=messages,
            )
        except a.RateLimitError as e:
            raise LLMUnavailable("rate limited by the model provider") from e
        except a.AuthenticationError as e:
            raise LLMUnavailable("the model provider rejected the credentials") from e
        except a.APIStatusError as e:
            raise LLMUnavailable(f"model provider error {e.status_code}") from e
        except a.APIConnectionError as e:
            raise LLMUnavailable("cannot reach the model provider") from e
        except Exception:  # noqa: BLE001 - Never expose provider exceptions containing secrets.
            # Provider exception bodies may contain credentials or request data.
            raise LLMUnavailable("model provider request failed") from None
        u = r.usage
        usage = {"input": u.input_tokens, "output": u.output_tokens,
                 "cacheRead": u.cache_read_input_tokens or 0, "cacheWrite": u.cache_creation_input_tokens or 0}
        log.info("llm call", extra={"model": r.model, "stop": r.stop_reason, "request_id": r._request_id, **usage})
        return Reply([b.to_dict() for b in r.content], r.stop_reason or "end_turn", usage, r.model)


# ---------- deterministic fake ----------

SAN = re.compile(r"\b(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?")


class FakeLLM:
    """Keyword policy: first call asks for tools, second call writes from their results."""

    name = "fake"

    RULES = (
        (("opponent", "they play", "he play", "she play", "their move", "usually play"), ("opponent_moves", {})),
        (("idea", "plan in", "what is this opening", "theory", "name of"), ("opening_knowledge", {})),
        (("opening", "repertoire"), ("scout_report", {"section": "openings"})),
        (("pattern", "tactic", "miss"), ("scout_report", {"section": "patterns"})),
        (("mistake", "blunder"), ("scout_report", {"section": "mistakes"})),
        (("prepare", "aim", "avoid", "priorit", "plan against"), ("scout_report", {"section": "priorities"})),
        (("record", "summary", "how good", "accuracy", "clock", "time trouble"), ("scout_report", {"section": "summary"})),
        (("human", "practical", "rating", "would a"), ("human_eval", {})),
        (("best move", "engine", "who is better", "evaluate", "eval", "winning", "better"), ("engine_eval", {"lines": 3})),
        (("hanging", "material", "check", "mate in", "attacked", "pieces"), ("position_facts", {})),
    )

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        last = messages[-1]
        if not tools:  # a writing call (prep sections): restate the data it was given
            return Reply([{"type": "text", "text": self._write(_user_text(last))}], "end_turn", {"input": 0, "output": 0}, self.name)
        if isinstance(last["content"], list) and any(b.get("type") == "tool_result" for b in last["content"]):
            return Reply([{"type": "text", "text": self._answer(last["content"])}], "end_turn", {"input": 0, "output": 0}, self.name)
        question = _user_text(last).lower()
        fen = _context_fen(last)
        calls = []
        for keys, (tool, args) in self.RULES:
            if any(k in question for k in keys):
                a = dict(args)
                if tool in ("position_facts", "engine_eval", "human_eval", "opponent_moves", "opening_knowledge"):
                    a["fen"] = fen
                if tool == "opening_knowledge":
                    a["query"] = _user_text(last)
                if tool == "human_eval":
                    a["rating"] = _context_rating(last) or 1500
                calls.append((tool, a))
        moves = SAN.findall(_user_text(last))
        if moves and ("after" in question or "if i play" in question or "what if" in question):
            calls.insert(0, ("play_moves", {"fen": fen, "moves": moves}))
        if not calls:
            calls = [("position_facts", {"fen": fen})]
        seen, blocks = set(), []
        for i, (tool, a) in enumerate(calls):
            if tool in seen:
                continue
            seen.add(tool)
            blocks.append({"type": "tool_use", "id": f"fake_{len(messages)}_{i}", "name": tool, "input": a})
        return Reply(blocks[:3], "tool_use", {"input": 0, "output": 0}, self.name)

    @staticmethod
    def _write(brief: str) -> str:
        try:
            b = json.loads(brief)
        except ValueError:
            return brief[:400]
        data = b.get("data", {})
        lines = [b.get("goal", "")]
        for key, val in sorted(data.items()):
            if isinstance(val, list) and val:
                for item in val[:4]:
                    if isinstance(item, dict):
                        lines.append("- " + ", ".join(f"{k}: {v}" for k, v in sorted(item.items()) if not isinstance(v, (dict, list)) and k != "fen"))
            elif isinstance(val, (str, int, float)):
                lines.append(f"- {key}: {val}")
        return "\n".join(lines)

    @staticmethod
    def _answer(results: list[dict]) -> str:
        parts = []
        for b in results:
            try:
                data = json.loads(b["content"]) if isinstance(b["content"], str) else b["content"]
            except (ValueError, TypeError):
                data = b["content"]
            if b.get("is_error"):
                parts.append(f"I could not get that: {data}")
            elif isinstance(data, dict) and "before" in data and "after" in data:
                before, after = data["before"]["lines"], data["after"]["lines"]
                if not before or not after:
                    parts.append("The engine did not return both evaluations, so I cannot judge the move.")
                    continue
                parts.append(f"The move was {data['played']}. The engine preferred {before[0]['move']} before the move. "
                             f"The evaluation changed from {before[0]['score']} to {after[0]['score']} "
                             f"(White's perspective, pawns or mate distance). "
                             f"The engine's best reply is {after[0]['move']}.")
            elif isinstance(data, dict) and "lines" in data and data["lines"]:
                ln = data["lines"][0]
                parts.append(f"The engine's best move is {ln['move']} (score {ln['score']} from White's side).")
            elif isinstance(data, dict) and "likelyMoves" in data:
                mv = data["likelyMoves"][0] if data["likelyMoves"] else None
                c = data["sideToMoveChances"]
                parts.append(f"Players around {data['band']} score about {round(100 * (c['win'] + c['draw'] / 2))}% here"
                             + (f" and most often play {mv['san']}." if mv else "."))
            elif isinstance(data, dict) and "moves" in data and "games" in data:
                if data["moves"]:
                    m = data["moves"][0]
                    parts.append(f"In {data['games']} games they played {m['san']} most often ({m['count']} times).")
                else:
                    parts.append("They have not reached this position in the scouted games.")
            elif isinstance(data, dict) and "hangingPieces" in data:
                h = ", ".join(f"{p['piece']} on {p['square']}" for p in data["hangingPieces"]) or "nothing"
                parts.append(f"{data['sideToMove'].capitalize()} to move. Material balance {data['material']['balance']:+d}. Hanging: {h}."
                             + (f" Mate in one: {', '.join(data['mateInOne'])}." if data["mateInOne"] else ""))
            elif isinstance(data, dict) and "passages" in data:
                if data["passages"]:
                    p = data["passages"][0]
                    parts.append(f"{p['text'][:240]} [1] ({p['source']}: {p['title']})")
                else:
                    parts.append("I found nothing on this opening.")
            elif isinstance(data, dict) and "played" in data:
                parts.append(f"After {' '.join(data['played'])} the position is {data['fen']}." if data.get("ok")
                             else f"{data.get('illegal')} is not legal there.")
            else:
                parts.append("From the report: " + json.dumps(data, sort_keys=True)[:400])
        return " ".join(parts)


def _user_text(msg: dict) -> str:
    c = msg["content"]
    if isinstance(c, str):
        return c
    return " ".join(b.get("text", "") for b in c if b.get("type") == "text" and not b.get("text", "").startswith("<context>"))


def _context(msg: dict) -> dict:
    c = msg["content"]
    if isinstance(c, list):
        for b in c:
            t = b.get("text", "") if b.get("type") == "text" else ""
            if t.startswith("<context>"):
                return json.loads(t.removeprefix("<context>").removesuffix("</context>"))
    return {}


def _context_fen(msg: dict) -> str:
    return _context(msg).get("fen", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")


def _context_rating(msg: dict) -> int | None:
    return _context(msg).get("opponentRating")


def from_env() -> LLM:
    """SKEWER_LLM=anthropic|fake. Default: anthropic when Anthropic credentials are configured, else fake."""
    mode = os.environ.get("SKEWER_LLM", "auto")
    has_creds = any(os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"))
    if mode == "anthropic" or (mode == "auto" and has_creds):
        return AnthropicLLM(model=os.environ.get("SKEWER_LLM_MODEL", "claude-opus-5-5"), effort=os.environ.get("SKEWER_LLM_EFFORT", "medium"))
    return FakeLLM()
