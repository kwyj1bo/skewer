-- A model and its training-only empirical policy form one immutable artifact.
ALTER TABLE bot_models ADD COLUMN historical_policy JSONB;
