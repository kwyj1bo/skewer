import os

import chess
import pytest

from skewer_assistant.rag import CORPUS, OpeningIndex, epd


def doc(i, title, text, moves):
    b = chess.Board()
    for m in moves.split():
        b.push_san(m)
    return {"id": f"d{i}", "source": "Wikibooks Chess Opening Theory (CC BY-SA 4.0)", "title": title, "url": f"u{i}",
            "text": text, "epd": epd(b), "moves": moves}


DOCS = [
    doc(0, "Sicilian Defence", "Black fights for d4 asymmetrically with the c-pawn; plans of queenside counterplay.", "e4 c5"),
    doc(1, "French Defence", "Black builds a solid pawn chain and later attacks it with c5 and f6.", "e4 e6"),
    doc(2, "Queen's Gambit", "White offers the c-pawn to deflect the d5 pawn and win the centre.", "d4 d5 c4"),
    doc(3, "Ruy Lopez", "The Spanish: the bishop pressures the knight that defends e5.", "e4 e5 Nf3 Nc6 Bb5"),
    doc(4, "Italian Game", "The bishop eyes f7; quiet Giuoco Pianissimo plans with d3.", "e4 e5 Nf3 Nc6 Bc4"),
    doc(5, "Caro-Kann", "Black supports d5 with c6 and develops the light-squared bishop first.", "e4 c6"),
]


def test_text_query_finds_named_opening():
    idx = OpeningIndex(DOCS, dims=4)
    assert idx.search("spanish bishop pressure on the knight", k=1)[0].doc["title"] == "Ruy Lopez"


def test_exact_position_wins_over_vague_text():
    idx = OpeningIndex(DOCS, dims=4)
    hits = idx.search("what are the plans here?", moves=["e4", "c6"], k=3)
    assert hits[0].doc["title"] == "Caro-Kann" and hits[0].ranks.get("position") == 1


def test_position_falls_back_to_nearest_known_ancestor():
    idx = OpeningIndex(DOCS, dims=4)
    hits = idx.search("ideas", moves=["e4", "c5", "Nf3", "d6"], k=1)
    assert hits[0].doc["title"] == "Sicilian Defence"


@pytest.mark.skipif(not os.path.exists(CORPUS), reason="corpus not built")
def test_shipped_corpus_loads_and_answers():
    idx = OpeningIndex.load()
    hits = idx.search("Najdorf", moves=["e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3", "a6"], k=5)
    assert any("Najdorf" in h.doc["title"] or "a6" in h.doc.get("moves", "") for h in hits)
