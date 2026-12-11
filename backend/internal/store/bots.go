package store

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// Bot is a trained opponent model (without its bytes).
type Bot struct {
	ID          int64           `json:"id"`
	PlayerID    int64           `json:"playerId"`
	BaseModel   string          `json:"baseModel"`
	Personal    bool            `json:"personal"`
	Games       int             `json:"games"`
	Positions   int             `json:"positions"`
	Temperature float64         `json:"temperature"`
	SHA256      string          `json:"sha256"`
	Metrics     json.RawMessage `json:"metrics"`
	CreatedAt   time.Time       `json:"createdAt"`
}

// BotJob is the state of the newest ml.bot job for a player.
type BotJob struct {
	Status    string    `json:"status"`
	Error     *string   `json:"error,omitempty"`
	UpdatedAt time.Time `json:"updatedAt"`
}

func (s *Store) LatestBot(ctx context.Context, playerID int64) (Bot, error) {
	var b Bot
	err := s.Pool.QueryRow(ctx, `SELECT id, player_id, base_model, personal, games, positions, temperature, sha256, metrics, created_at
		FROM bot_models WHERE player_id = $1 ORDER BY created_at DESC LIMIT 1`, playerID).
		Scan(&b.ID, &b.PlayerID, &b.BaseModel, &b.Personal, &b.Games, &b.Positions, &b.Temperature, &b.SHA256, &b.Metrics, &b.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return b, ErrNotFound
	}
	return b, err
}

// BotModel returns a model's ONNX bytes and hash.
func (s *Store) BotModel(ctx context.Context, id int64) ([]byte, string, error) {
	var blob []byte
	var sha string
	err := s.Pool.QueryRow(ctx, `SELECT onnx, sha256 FROM bot_models WHERE id = $1`, id).Scan(&blob, &sha)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, "", ErrNotFound
	}
	return blob, sha, err
}

func (s *Store) LatestBotJob(ctx context.Context, playerID int64) (BotJob, error) {
	var j BotJob
	err := s.Pool.QueryRow(ctx, `SELECT status, last_error, updated_at FROM jobs
		WHERE kind = 'ml.bot' AND (payload->>'playerId')::bigint = $1 ORDER BY id DESC LIMIT 1`, playerID).
		Scan(&j.Status, &j.Error, &j.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return j, ErrNotFound
	}
	return j, err
}
