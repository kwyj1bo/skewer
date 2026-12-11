# Opening corpus

`openings.jsonl` holds the passages the assistant retrieves from. Each line is one passage with its source and URL.

| Source | Passages | Licence |
|---|---|---|
| [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) | 3865 | CC0 |
| [Wikibooks: Chess Opening Theory](https://en.wikibooks.org/wiki/Chess_Opening_Theory) | 445 | CC BY-SA 4.0 |

The Wikibooks passages are short extracts of the original pages. Each passage keeps the page URL, and the assistant cites that URL when it uses the passage. The extracts are shared under the same licence (CC BY-SA 4.0).

Rebuild: `uv run python -m skewer_assistant.corpus` (the pages are cached in `data/wikibooks_cache`).
