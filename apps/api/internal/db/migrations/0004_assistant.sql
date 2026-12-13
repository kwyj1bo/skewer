-- Assistant conversations. Messages are stored exactly as sent to the model
-- (append-only), so a thread can be resumed after a restart.
CREATE TABLE assistant_threads (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    scout_id   UUID REFERENCES scouts (id) ON DELETE SET NULL,
    messages   JSONB NOT NULL DEFAULT '[]',
    turns      INT NOT NULL DEFAULT 0,
    model      TEXT NOT NULL DEFAULT '',
    usage      JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX assistant_threads_updated_idx ON assistant_threads (updated_at);
