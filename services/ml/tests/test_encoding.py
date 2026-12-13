import chess
import numpy as np

from skewer_ml.encoding import encode_board, encode_planes, index_to_move, legal_mask, move_index


def test_start_position_planes():
    p = encode_planes(chess.Board())
    assert p.shape == (17, 8, 8)
    assert p[0, 1].sum() == 8  # my pawns on rank 2
    assert p[6, 6].sum() == 8  # their pawns on rank 7
    assert p[5, 0, 4] == 1  # my king on e1
    assert p[12:16].mean() == 1  # all castling rights
    assert p[16].sum() == 0


def test_black_to_move_is_mirrored():
    b = chess.Board()
    b.push_san("e4")
    p = encode_planes(b)
    # Black's pawns are now "my" pawns on rank 2 of the mirrored frame.
    assert p[0, 1].sum() == 8
    # White's e-pawn sits on e4 -> mirrored to e5 (rank index 4).
    assert p[6, 4, 4] == 1
    assert p[5, 0, 4] == 1  # black king e8 -> e1


def test_move_index_roundtrip_both_colours():
    b = chess.Board()
    for san in ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"]:
        mv = b.parse_san(san)
        assert index_to_move(move_index(mv, b.turn), b) == mv
        b.push(mv)


def test_legal_mask_and_promotion():
    b = chess.Board("8/P7/8/8/8/8/8/K6k w - - 0 1")
    mask = legal_mask(b)
    idx = move_index(chess.Move.from_uci("a7a8q"), chess.WHITE)
    assert mask[idx]
    assert index_to_move(idx, b) == chess.Move.from_uci("a7a8q")
    assert mask.sum() == len([m for m in b.legal_moves if m.promotion in (None, chess.QUEEN)])


def test_en_passant_only_when_capturable():
    b = chess.Board()
    for san in ["e4", "a6", "e5", "d5"]:
        b.push_san(san)
    e = encode_board(b)
    assert e.ep >= 0  # exd6 is legal
    b2 = chess.Board()
    b2.push_san("e4")
    assert encode_board(b2).ep == -1  # nothing can capture on e3


def test_planes_are_deterministic():
    b = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
    assert np.array_equal(encode_planes(b), encode_planes(b.copy()))
