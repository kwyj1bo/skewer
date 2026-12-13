-- Opponent bots: a model per player, trained by the Python ML worker.
CREATE TABLE bot_models (
    id          BIGSERIAL PRIMARY KEY,
    player_id   BIGINT NOT NULL REFERENCES players (id) ON DELETE CASCADE,
    base_model  TEXT NOT NULL,             -- e.g. base-1500
    personal    BOOLEAN NOT NULL,          -- false: fine-tuning did not beat the base model, which is served instead
    games       INT NOT NULL,
    positions   INT NOT NULL,
    temperature REAL NOT NULL,             -- sampling temperature fitted on held-out games
    onnx        BYTEA NOT NULL,            -- int8 ONNX model, about 0.7 MB
    sha256      TEXT NOT NULL,
    metrics     JSONB NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX bot_models_player_idx ON bot_models (player_id, created_at DESC);
