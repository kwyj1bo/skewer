-- The exact games behind each finished report (its manifest). Everything
-- derived from a report later (patterns, the practice book, puzzles) reads
-- these games, so it can never mix in games from another time control or a
-- later download. Older scouts have no rows; readers fall back to the player.
CREATE TABLE scout_games (
    scout_id UUID NOT NULL REFERENCES scouts (id) ON DELETE CASCADE,
    game_id  BIGINT NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    PRIMARY KEY (scout_id, game_id)
);
CREATE INDEX scout_games_game_idx ON scout_games (game_id);

-- Backfill finished scouts with the games the report builder would have read
-- (same rule as store.RecentGames, capped at the report's newest game).
INSERT INTO scout_games (scout_id, game_id)
SELECT s.id, g.id
FROM scouts s
CROSS JOIN LATERAL (
    SELECT g.id FROM games g
    WHERE (g.white_id = s.player_id OR g.black_id = s.player_id)
      AND (s.time_class = 'all' OR g.time_class = s.time_class)
      AND (s.games_up_to IS NULL OR g.played_at <= s.games_up_to)
    ORDER BY g.played_at DESC
    LIMIT s.max_games
) g
WHERE s.status = 'done';
