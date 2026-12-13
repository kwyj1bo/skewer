-- Multi-line engine analysis of single positions, used by the deep check of
-- reported mistakes and by training puzzles. The key includes the search
-- settings and the engine name, so a deeper search or a new engine version
-- never reads an answer computed under other settings.
CREATE TABLE position_lines (
    hash       BIGINT NOT NULL,
    depth      SMALLINT NOT NULL,
    multipv    SMALLINT NOT NULL,
    engine     TEXT NOT NULL,
    lines      JSONB NOT NULL,   -- [{move, cp, mate, pv, depth}], White's view, best first
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (hash, depth, multipv, engine)
);
