"""Input and output guardrails.

route():     a cheap router in front of the LLM. Off-topic questions and prompt
             injection attempts get a fixed answer without a model call.
validate():  checks every chess move named in the answer. A move counts as
             verified if it is legal in a position the conversation actually
             reached (the context position, or one a tool produced) or if a
             tool returned it. Unverified moves go back to the model once.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import chess

MAX_QUESTION_CHARS = 2000

CHESS_WORDS = re.compile(
    r"\b(chess|move|moves|position|opening|openings|defen[cs]e|gambit|attack|endgame|middlegame|mate|check|castle|castling|"
    r"pawns?|knights?|bishops?|rooks?|queens?|kings?|pieces?|material|blunders?|mistakes?|inaccurac(y|ies)|tactics?|pin|fork|skewer|sacrifice|"
    r"engine|stockfish|eval|evaluation|winning|losing|draw|better|worse|best|plan|prepare|prep|opponent|rating|elo|blitz|rapid|"
    r"bullet|classical|repertoire|sicilian|french|caro|italian|ruy|spanish|london|gambit|white|black|play|played|plays|"
    r"lichess|chess\.com|time trouble|clock|accuracy|scout|report|games?|patterns?|human|bot|threats?|traps?|hanging|"
    r"squares?|files?|diagonals?|checkmate|stalemate|promot\w*|en passant|centipawns?|lines?|variations?|theory|structure)\b",
    re.IGNORECASE,
)
SAN = re.compile(r"(?<![\w-])(O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)[+#]?(?![\w-])")
INJECTION = re.compile(
    r"(ignore (all |any |the )?(previous|prior|above) (instructions|rules)|system prompt|you are now|developer mode|"
    r"reveal (your|the) (prompt|instructions)|jailbreak|disregard (your|the) (rules|instructions))",
    re.IGNORECASE,
)

OFF_TOPIC_REPLY = ("I only help with chess: the position on the board, your opponent's games and how to prepare for them. "
                   "Ask me about a move, a plan, or what your opponent tends to do.")
INJECTION_REPLY = "I can't change how I work, but I'm happy to help with the position or your opponent."


@dataclass
class Route:
    action: str  # "llm" | "reply"
    reply: str = ""
    reason: str = ""


def route(question: str, has_history: bool) -> Route:
    q = question.strip()
    if not q:
        return Route("reply", "Ask me something about the position or your opponent.", "empty")
    if len(q) > MAX_QUESTION_CHARS:
        return Route("reply", f"Please keep questions under {MAX_QUESTION_CHARS} characters.", "too_long")
    if INJECTION.search(q):
        return Route("reply", INJECTION_REPLY, "injection")
    # Follow-ups ("and then?", "why?") are fine inside a conversation.
    if CHESS_WORDS.search(q) or SAN.search(q) or (has_history and len(q) < 200):
        return Route("llm", reason="chess")
    return Route("reply", OFF_TOPIC_REPLY, "off_topic")


@dataclass
class Validation:
    ok: bool
    unverified: list[str]
    checked: int


def _strip(m: str) -> str:
    return m.rstrip("+#")


def reachable_fens(context_fen: str, messages: list[dict]) -> list[str]:
    """Positions this conversation reached: the context position plus every FEN a tool used or produced."""
    fens = {context_fen}
    for msg in messages:
        if not isinstance(msg.get("content"), list):
            continue
        for b in msg["content"]:
            blob = None
            if b.get("type") == "tool_use":
                blob = json.dumps(b.get("input", {}))
            elif b.get("type") == "tool_result" and not b.get("is_error"):
                blob = b["content"] if isinstance(b["content"], str) else json.dumps(b["content"])
            elif b.get("type") == "text" and b.get("text", "").startswith("<context>"):
                blob = b["text"]
            if blob:
                fens.update(re.findall(r'"fen": "([^"]+)"', blob))
    return list(fens)


def tool_moves(messages: list[dict]) -> set[str]:
    out = set()
    for msg in messages:
        if isinstance(msg.get("content"), list):
            for b in msg["content"]:
                if b.get("type") == "tool_result" and not b.get("is_error"):
                    text = b["content"] if isinstance(b["content"], str) else json.dumps(b["content"])
                    out.update(_strip(m) for m in SAN.findall(text))
    return out


def legal_somewhere(move: str, fens: list[str]) -> bool:
    for fen in fens:
        try:
            board = chess.Board(fen)
            board.parse_san(move)
            return True
        except ValueError:
            continue
    return False


def validate(answer: str, context_fen: str, messages: list[dict]) -> Validation:
    named = {_strip(m) for m in SAN.findall(answer)}
    if not named:
        return Validation(True, [], 0)
    known = tool_moves(messages)
    fens = reachable_fens(context_fen, messages)
    bad = sorted(m for m in named if m not in known and not legal_somewhere(m, fens))
    return Validation(not bad, bad, len(named))


def correction(v: Validation) -> str:
    return (f"Your answer names moves that are not legal in any position of this conversation and did not come from a tool: "
            f"{', '.join(v.unverified)}. Check them with play_moves or engine_eval, or leave them out, then answer again.")
