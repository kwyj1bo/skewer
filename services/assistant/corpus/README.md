# Opening corpus

`openings.jsonl` is the assistant's retrieval corpus. Each line is one passage.
It was built with `uv run python -m skewer_assistant.corpus --pages 400`.

Sources and licences:

- **Lichess chess-openings** (https://github.com/lichess-org/chess-openings), CC0. Gives the names, ECO codes and move orders.
- **Wikibooks, Chess Opening Theory** (https://en.wikibooks.org/wiki/Chess_Opening_Theory), CC BY-SA 4.0. Gives the prose about plans and ideas.
  Each passage keeps its source URL, and the assistant cites that URL. The Wikibooks passages are used under CC BY-SA 4.0 and are attributed to the Wikibooks contributors.

Retrieval quality on the 30 synthetic queries in `eval/rag_golden.jsonl` (`uv run python -m skewer_assistant.rag_eval`):

| ranker | recall@5 | MRR@10 |
|---|---|---|
| BM25 | 0.50 | 0.34 |
| dense (LSA) | 0.63 | 0.53 |
| hybrid, plain RRF | 0.73 | 0.67 |
| hybrid, position match x2 | **0.90** | **0.83** |
