-- Legacy models have unknown scope and must not be offered as a scoped bot.
ALTER TABLE bot_models ADD COLUMN time_class TEXT;
CREATE INDEX bot_models_scope_idx ON bot_models (player_id, time_class, created_at DESC);
CREATE TABLE bot_fetch_runs (
    job_id BIGINT PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    time_class TEXT NOT NULL,
    full_history BOOLEAN NOT NULL,
    complete BOOLEAN NOT NULL DEFAULT false,
    cursor TEXT NOT NULL DEFAULT '',
    fetched_games INT NOT NULL DEFAULT 0,
    new_games INT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX bot_fetch_scope_idx ON bot_fetch_runs(player_id, time_class, job_id DESC);
CREATE TABLE bot_fetch_seen (
    job_id BIGINT NOT NULL REFERENCES bot_fetch_runs(job_id) ON DELETE CASCADE,
    external_id TEXT NOT NULL,
    PRIMARY KEY(job_id, external_id)
);
ALTER TABLE bot_models ADD COLUMN training_job_id BIGINT UNIQUE;
