-- Match-prep plans and documents written by the assistant's prep agent.
CREATE TABLE prep_docs (
    id         UUID PRIMARY KEY,
    scout_id   UUID REFERENCES scouts (id) ON DELETE CASCADE,
    status     TEXT NOT NULL CHECK (status IN ('awaiting_approval', 'writing', 'done', 'failed')),
    body       JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX prep_docs_scout_idx ON prep_docs (scout_id, created_at DESC);
