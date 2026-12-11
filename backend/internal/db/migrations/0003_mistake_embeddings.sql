-- Tactical themes and embeddings of judged mistakes, written by the ML worker
-- (ml.patterns). The embedding powers "similar mistakes" search.
CREATE TABLE mistake_embeddings (
    game_id    BIGINT NOT NULL,
    ply        SMALLINT NOT NULL,
    player_id  BIGINT NOT NULL REFERENCES players (id) ON DELETE CASCADE,
    embedding  vector(64) NOT NULL,
    missed     JSONB NOT NULL,   -- theme -> probability, position before the mistake
    allowed    JSONB NOT NULL,   -- theme -> probability, position after it
    cluster    INT,              -- HDBSCAN cluster within the player's mistakes, -1 = noise
    model      TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (game_id, ply),
    FOREIGN KEY (game_id, ply) REFERENCES mistakes (game_id, ply) ON DELETE CASCADE
);
CREATE INDEX mistake_embeddings_player_idx ON mistake_embeddings (player_id);
CREATE INDEX mistake_embeddings_hnsw ON mistake_embeddings USING hnsw (embedding vector_cosine_ops);
