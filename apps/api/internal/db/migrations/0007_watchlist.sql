-- Watchlist: a signed-in user follows a player; a daily job re-scouts them
-- and writes an in-app notification describing what changed.
CREATE TABLE watchlist (
    user_id    BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    player_id  BIGINT NOT NULL REFERENCES players (id) ON DELETE CASCADE,
    time_class TEXT NOT NULL DEFAULT 'all',
    max_games  INT NOT NULL DEFAULT 100,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, player_id)
);
CREATE INDEX watchlist_player_idx ON watchlist (player_id);

CREATE TABLE notifications (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    player_id  BIGINT NOT NULL REFERENCES players (id) ON DELETE CASCADE,
    scout_id   UUID NOT NULL REFERENCES scouts (id) ON DELETE CASCADE,
    changes    JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    read_at    TIMESTAMPTZ,
    UNIQUE (user_id, scout_id)  -- a retried diff job never notifies twice
);
CREATE INDEX notifications_user_idx ON notifications (user_id, created_at DESC);

-- One row per scheduled run: a cron tick that fires twice (two workers, a
-- restart) inserts once, so the run happens once.
CREATE TABLE scheduler_runs (
    name       TEXT NOT NULL,
    slot       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (name, slot)
);
