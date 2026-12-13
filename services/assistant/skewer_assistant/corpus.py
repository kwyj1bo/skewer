"""Builds the opening knowledge corpus.

Two sources, both with a citation URL per passage:
  * lichess-org/chess-openings (CC0), the same table the Go backend uses to
    name openings: one passage per named opening, keyed by its position.
  * Wikibooks "Chess Opening Theory" (CC BY-SA 4.0): the page for each
    move sequence up to MAX_PLIES deep that a named opening passes through,
    split into section-sized passages.

    uv run python -m skewer_assistant.corpus --out data/openings.jsonl

Fetching is polite: one page at a time, one request per 1.5 s, maxlag set,
retries honour Retry-After, and pages are cached so reruns fetch nothing.
Page text is stored as data; nothing in it is ever treated as instructions.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import time

import chess
import chess.pgn
import httpx

TSV = os.path.join(os.path.dirname(__file__), "../../../apps/api/internal/chessx/openings/openings.tsv")
API = "https://en.wikibooks.org/w/api.php"
UA = "skewer-corpus/0.1 (open-source chess study tool)"
MAX_PLIES = 6
MAX_CHARS = 1200
CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "wikibooks_cache")


def fetch_page(client: httpx.Client, title: str, pace: list[float], tries: int = 5) -> dict | None:
    """One page, cached on disk. Retries 429/5xx with backoff, honouring Retry-After."""
    path = os.path.join(CACHE, hashlib.sha1(title.encode()).hexdigest() + ".json")
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    for attempt in range(tries):
        wait = 1.5 - (time.monotonic() - pace[0])
        if wait > 0:
            time.sleep(wait)
        pace[0] = time.monotonic()
        try:
            r = client.get(API, params={"action": "query", "format": "json", "prop": "extracts|info", "inprop": "url",
                                        "explaintext": 1, "redirects": 1, "titles": title, "maxlag": 5})
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500 or "maxlag" in r.text[:200]:
            ra = r.headers.get("retry-after", "")
            time.sleep(float(ra) if ra.replace(".", "", 1).isdigit() else 5 * 2 ** attempt)
            continue
        if r.status_code != 200:
            return None
        try:
            page = next(iter(r.json()["query"]["pages"].values()))
        except (ValueError, KeyError, StopIteration):
            return None
        os.makedirs(CACHE, exist_ok=True)
        with open(path, "w") as f:
            json.dump(page, f)
        return page
    print(f"gave up on {title}", file=sys.stderr)
    return None


def epd(board: chess.Board) -> str:
    return " ".join(board.fen().split()[:4])


def read_openings(path: str = TSV) -> list[dict]:
    out = []
    with open(path) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            game = chess.pgn.read_game(io.StringIO(row["pgn"]))
            if game is None:
                continue
            board = game.board()
            sans = []
            for mv in game.mainline_moves():
                sans.append(board.san(mv))
                board.push(mv)
            out.append({"eco": row["eco"], "name": row["name"], "pgn": row["pgn"], "sans": sans, "epd": epd(board)})
    return out


def wikibooks_title(sans: list[str]) -> str:
    parts = []
    for i, s in enumerate(sans):
        parts.append(f"{i // 2 + 1}. {s}" if i % 2 == 0 else f"{i // 2 + 1}...{s}")
    return "Chess Opening Theory/" + "/".join(parts)


def opening_passages(openings: list[dict]) -> list[dict]:
    docs = []
    for o in openings:
        family = o["name"].split(":")[0]
        text = (f"{o['name']} (ECO {o['eco']}). Moves: {o['pgn']}. "
                f"Part of the {family} family. Reached after {len(o['sans'])} half-moves.")
        docs.append({"id": f"eco:{o['eco']}:{o['name']}", "source": "lichess-org/chess-openings", "title": o["name"],
                     "url": "https://github.com/lichess-org/chess-openings", "text": text, "epd": o["epd"], "eco": o["eco"],
                     "moves": " ".join(o["sans"])})
    return docs


def split_sections(title: str, extract: str) -> list[tuple[str, str]]:
    """Splits a plain-text extract on '== heading ==' lines; drops reference/stub sections."""
    out, head, buf = [], title.rsplit("/", 1)[-1], []
    for line in extract.splitlines():
        m = re.match(r"^=+\s*(.*?)\s*=+$", line.strip())
        if m:
            if buf:
                out.append((head, " ".join(buf)))
            head, buf = m.group(1), []
        elif line.strip():
            buf.append(line.strip())
    if buf:
        out.append((head, " ".join(buf)))
    skip = re.compile(r"references|further reading|external links|see also|theory table|statistics", re.I)
    passages = []
    for h, body in out:
        if skip.search(h) or len(body) < 80:
            continue
        while body:
            cut = body[:MAX_CHARS]
            if len(body) > MAX_CHARS and ". " in cut:
                cut = cut[: cut.rfind(". ") + 1]
            passages.append((h, cut.strip()))
            body = body[len(cut):].strip()
    return passages


def fetch_wikibooks(openings: list[dict], limit: int, client: httpx.Client) -> list[dict]:
    seqs: dict[tuple, str] = {}
    for o in openings:
        for n in range(1, min(len(o["sans"]), MAX_PLIES) + 1):
            key = tuple(o["sans"][:n])
            seqs.setdefault(key, o["name"] if n == len(o["sans"]) else "")
    # Shallow lines first: they are the most visited pages and the most general.
    order = sorted(seqs, key=lambda k: (len(k), k))[:limit]
    docs, pace = [], [0.0]
    for i, key in enumerate(order):
        title = wikibooks_title(list(key))
        page = fetch_page(client, title, pace)
        if page is None:
            continue
        extract = page.get("extract") or ""
        if not extract.strip():
            continue
        board = chess.Board()
        for s in key:
            board.push_san(s)
        for j, (head, body) in enumerate(split_sections(title, extract)):
            docs.append({"id": f"wb:{'/'.join(key)}#{j}", "source": "Wikibooks Chess Opening Theory (CC BY-SA 4.0)",
                         "title": f"{' '.join(key)} — {head}", "url": page.get("fullurl", ""), "text": body,
                         "epd": epd(board), "moves": " ".join(key)})
        if (i + 1) % 25 == 0:
            print(f"{i + 1}/{len(order)} pages, {len(docs)} passages", file=sys.stderr)
    return docs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="corpus/openings.jsonl")
    ap.add_argument("--pages", type=int, default=300)
    a = ap.parse_args()
    openings = read_openings()
    docs = opening_passages(openings)
    with httpx.Client(headers={"User-Agent": UA}, timeout=20) as client:
        docs += fetch_wikibooks(openings, a.pages, client)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(f"wrote {len(docs)} passages to {a.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
