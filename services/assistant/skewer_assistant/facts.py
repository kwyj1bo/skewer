"""Exact facts about a position, computed with python-chess.

LLMs misread boards: they invent pieces, miss checks and suggest illegal
moves. Everything the assistant says about the position itself comes from
here, so the model only has to explain, never to calculate.
"""

from __future__ import annotations

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}


def parse(fen: str) -> chess.Board:
    try:
        board = chess.Board(fen)
    except ValueError as e:
        raise ValueError(f"invalid FEN: {e}") from e
    if not board.is_valid():
        raise ValueError("invalid position: " + str(board.status()).replace("Status.", ""))
    return board


def color_name(c: chess.Color) -> str:
    return "white" if c == chess.WHITE else "black"


def material(board: chess.Board) -> dict:
    out = {}
    for c in (chess.WHITE, chess.BLACK):
        out[color_name(c)] = {
            "points": sum(VALUES[p] * len(board.pieces(p, c)) for p in VALUES),
            "pieces": {NAMES[p]: len(board.pieces(p, c)) for p in VALUES if p != chess.KING},
        }
    out["balance"] = out["white"]["points"] - out["black"]["points"]
    return out


def hanging(board: chess.Board) -> list[dict]:
    """Pieces attacked by a cheaper piece, or attacked and not defended."""
    out = []
    for sq, piece in board.piece_map().items():
        if piece.piece_type == chess.KING:
            continue
        attackers = board.attackers(not piece.color, sq)
        if not attackers:
            continue
        defenders = board.attackers(piece.color, sq)
        cheapest = min(VALUES[board.piece_type_at(a)] or 100 for a in attackers)
        if not defenders or cheapest < VALUES[piece.piece_type]:
            out.append({"square": chess.square_name(sq), "piece": f"{color_name(piece.color)} {NAMES[piece.piece_type]}",
                        "attackedBy": sorted(chess.square_name(a) for a in attackers), "defended": bool(defenders)})
    return out


def position_facts(fen: str) -> dict:
    board = parse(fen)
    legal = list(board.legal_moves)
    checks = [board.san(m) for m in legal if board.gives_check(m)]
    captures = [board.san(m) for m in legal if board.is_capture(m)]
    mates = []
    for m in legal:
        board.push(m)
        if board.is_checkmate():
            mates.append(board.peek())
        board.pop()
    return {
        "fen": board.fen(),
        "sideToMove": color_name(board.turn),
        "inCheck": board.is_check(),
        "status": "checkmate" if board.is_checkmate() else "stalemate" if board.is_stalemate() else
                  "draw" if board.is_insufficient_material() else "ongoing",
        "material": material(board),
        "legalMoves": len(legal),
        "checks": checks[:12],
        "captures": captures[:12],
        "mateInOne": [board.san(m) for m in mates],
        "hangingPieces": hanging(board),
        "castling": {"white": [s for s, ok in (("O-O", board.has_kingside_castling_rights(chess.WHITE)),
                                               ("O-O-O", board.has_queenside_castling_rights(chess.WHITE))) if ok],
                     "black": [s for s, ok in (("O-O", board.has_kingside_castling_rights(chess.BLACK)),
                                               ("O-O-O", board.has_queenside_castling_rights(chess.BLACK))) if ok]},
        "pieces": {color_name(c): sorted(f"{NAMES[p.piece_type]} {chess.square_name(s)}" for s, p in board.piece_map().items() if p.color == c)
                   for c in (chess.WHITE, chess.BLACK)},
    }


def play_line(fen: str, moves: list[str]) -> dict:
    """Plays SAN or UCI moves from a position; stops at the first illegal one."""
    board = parse(fen)
    played = []
    for mv in moves:
        try:
            m = board.parse_san(mv)
        except ValueError:
            try:
                m = chess.Move.from_uci(mv)
                if m not in board.legal_moves:
                    raise ValueError
            except ValueError:
                return {"ok": False, "played": played, "illegal": mv, "fen": board.fen(),
                        "legalMoves": sorted(board.san(x) for x in board.legal_moves)[:40]}
        played.append(board.san(m))
        board.push(m)
    return {"ok": True, "played": played, "fen": board.fen()}
