package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

func (s *Store) BotHistory(ctx context.Context, id int64) (json.RawMessage, error) {
	var history json.RawMessage
	err := s.Pool.QueryRow(ctx, `SELECT coalesce(historical_policy,'null'::jsonb) FROM bot_models WHERE id=$1`, id).Scan(&history)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	return history, err
}
