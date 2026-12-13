-- The exact games behind each finished report (its manifest). Everything
-- derived from a report later (patterns, the practice book, puzzles) reads
-- these games, so it can never mix in games from another time control or a
-- later download. Scouts finished before this table existed get a
-- reconstructed manifest (below).
CREATE TABLE scout_games (
    scout_id UUID NOT NULL REFERENCES scouts (id) ON DELETE CASCADE,
    game_id  BIGINT NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    PRIMARY KEY (scout_id, game_id)
);
CREATE INDEX scout_games_game_idx ON scout_games (game_id);

-- Backfill finished scouts with the games the report builder would have read
-- (same rule as store.RecentGames), limited to games stored before the report
-- was finished and to the number of games the report says it analysed. Games
-- stored later (a later upload of older games, say) are never added. The
-- reconstruction is still an approximation for scouts made before manifests
-- existed; reconstructed is true on their rows.
ALTER TABLE scout_games ADD COLUMN reconstructed BOOLEAN NOT NULL DEFAULT false;

INSERT INTO scout_games (scout_id, game_id, reconstructed)
SELECT s.id, g.id, true
FROM scouts s
CROSS JOIN LATERAL (
    SELECT g.id FROM games g
    WHERE (g.white_id = s.player_id OR g.black_id = s.player_id)
      AND (s.time_class = 'all' OR g.time_class = s.time_class)
      AND (s.games_up_to IS NULL OR g.played_at <= s.games_up_to)
      AND g.created_at <= coalesce(s.finished_at, s.updated_at)
    ORDER BY g.played_at DESC
    LIMIT LEAST(s.max_games, coalesce((s.report->>'gamesAnalysed')::int, s.max_games))
) g
WHERE s.status = 'done' AND s.report IS NOT NULL;
