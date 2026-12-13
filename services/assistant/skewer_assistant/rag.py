"""Hybrid retrieval over the opening corpus.

Three rankers, fused with reciprocal rank fusion (RRF, k=60):
  * position: passages about the exact position on the board (EPD match)
    and, when the moves are known, the positions on the way to it;
  * BM25 over a chess-aware tokenizer (SAN moves are kept as tokens, move
    numbers dropped, so "1...c5" and "c5" match);
  * LSA: TF-IDF reduced with truncated SVD, cosine similarity. A small
    dense ranker that needs no model download or extra API key.

The position ranker is what general-purpose RAG lacks: a question like
"what is the plan here?" has no useful words, but the board says exactly
which opening pages apply.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

import chess
import numpy as np

CORPUS = os.path.join(os.path.dirname(__file__), "..", "corpus", "openings.jsonl")
RRF_K = 60
# An exact position match is the strongest evidence there is; weighted RRF keeps vague text
# ("plans?") from outvoting it. Chosen as 2 a priori, then checked on the eval set (see rag_eval).
POSITION_WEIGHT = 2.0
TOKEN = re.compile(r"O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?|[a-z]+", re.IGNORECASE)
STOP = frozenset("a an the of and or to in on at for is are was be by with as it its this that from into than then their there".split())  # noqa: SIM905


def tokens(text: str) -> list[str]:
    out = []
    for t in TOKEN.findall(text):
        if re.fullmatch(r"O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](=[QRBN])?", t):
            out.append(t)  # SAN keeps its case: Nf3 != nf3 matters less than Bc4 vs bc4 pawn captures
        else:
            t = t.lower()
            if t not in STOP and len(t) > 1:
                out.append(t)
    return out


def epd(board: chess.Board) -> str:
    return " ".join(board.fen().split()[:4])


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = np.array([len(d) for d in docs], dtype=np.float64)
        self.avg = float(self.len.mean()) if len(docs) else 0.0
        df = Counter(t for d in self.tf for t in d)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.index: dict[str, list[int]] = defaultdict(list)
        for i, d in enumerate(self.tf):
            for t in d:
                self.index[t].append(i)

    def scores(self, q: list[str]) -> dict[int, float]:
        out: dict[int, float] = defaultdict(float)
        for t in set(q):
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i in self.index[t]:
                f = self.tf[i][t]
                out[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return out


@dataclass
class Hit:
    doc: dict
    score: float
    ranks: dict


class OpeningIndex:
    def __init__(self, docs: list[dict], dims: int = 128):
        from sklearn.decomposition import TruncatedSVD
        from sklearn.feature_extraction.text import TfidfVectorizer

        self.docs = docs
        texts = [f"{d['title']} {d['title']} {d.get('moves', '')} {d['text']}" for d in docs]
        toks = [tokens(t) for t in texts]
        self.bm25 = BM25(toks)
        self.tfidf = TfidfVectorizer(analyzer=lambda s: tokens(s), sublinear_tf=True, min_df=2)
        x = self.tfidf.fit_transform(texts)
        self.svd = TruncatedSVD(n_components=min(dims, x.shape[1] - 1), random_state=0)
        z = self.svd.fit_transform(x)
        self.dense = z / np.maximum(np.linalg.norm(z, axis=1, keepdims=True), 1e-9)
        self.by_epd: dict[str, list[int]] = defaultdict(list)
        for i, d in enumerate(docs):
            if d.get("epd"):
                self.by_epd[d["epd"]].append(i)

    @classmethod
    def load(cls, path: str = CORPUS) -> OpeningIndex:
        with open(path) as f:
            return cls([json.loads(line) for line in f])

    # --- rankers ---

    def rank_bm25(self, query: str, n: int = 50) -> list[int]:
        s = self.bm25.scores(tokens(query))
        return [i for i, _ in sorted(s.items(), key=lambda kv: -kv[1])[:n]]

    def rank_dense(self, query: str, n: int = 50) -> list[int]:
        q = self.svd.transform(self.tfidf.transform([query]))[0]
        norm = np.linalg.norm(q)
        if norm == 0:
            return []
        sims = self.dense @ (q / norm)
        return [int(i) for i in np.argsort(-sims)[:n] if sims[i] > 0]

    def rank_position(self, fen: str | None, moves: list[str] | None = None, n: int = 50) -> list[int]:
        """Passages for the board position; with the moves that led there (SAN from the start),
        also for the earlier positions, deepest first, so a sideline still finds its parent opening."""
        chain: list[str] = []
        if moves:
            b = chess.Board()
            seen = [epd(b)]
            try:
                for m in moves:
                    b.push_san(m)
                    seen.append(epd(b))
            except ValueError:
                seen = seen[:1]
            chain = list(reversed(seen))
        if fen:
            try:
                e = epd(chess.Board(fen))
                chain = [e] + [c for c in chain if c != e]
            except ValueError:
                pass
        out: list[int] = []
        for e in chain:
            hits = sorted(self.by_epd.get(e, []), key=lambda i: self.docs[i]["source"].startswith("lichess"))  # prose first
            out.extend(i for i in hits if i not in out)
            if len(out) >= n:
                break
        return out[:n]

    def search(self, query: str, fen: str | None = None, moves: list[str] | None = None, k: int = 5,
               rankers: tuple[str, ...] = ("position", "bm25", "dense"), position_weight: float = POSITION_WEIGHT) -> list[Hit]:
        lists = {}
        if "position" in rankers:
            lists["position"] = self.rank_position(fen, moves)
        if "bm25" in rankers:
            lists["bm25"] = self.rank_bm25(query)
        if "dense" in rankers:
            lists["dense"] = self.rank_dense(query)
        fused: dict[int, float] = defaultdict(float)
        ranks: dict[int, dict] = defaultdict(dict)
        for name, ids in lists.items():
            w = position_weight if name == "position" else 1.0
            for r, i in enumerate(ids):
                fused[i] += w / (RRF_K + r + 1)
                ranks[i][name] = r + 1
        top = sorted(fused.items(), key=lambda kv: -kv[1])[:k]
        return [Hit(self.docs[i], s, ranks[i]) for i, s in top]
