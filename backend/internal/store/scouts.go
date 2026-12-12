package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
)

// Scout is one scouting run for a player.
type Scout struct {
	ID         string          `json:"id"`
	PlayerID   int64           `json:"playerId"`
	TimeClass  string          `json:"timeClass"`
	MaxGames   int             `json:"maxGames"`
	Status     string          `json:"status"`
	Progress   float64         `json:"progress"`
	Message    string          `json:"message"`
	Error      *string         `json:"error,omitempty"`
	GamesUpTo  *time.Time      `json:"gamesUpTo,omitempty"`
	Report     json.RawMessage `json:"report,omitempty"`
	CreatedAt  time.Time       `json:"createdAt"`
	UpdatedAt  time.Time       `json:"updatedAt"`
	FinishedAt *time.Time      `json:"finishedAt,omitempty"`
}

// EnrichmentJobs returns the state of the jobs that add to a finished report
// (deep check, patterns), keyed by job kind: queued, running, done or dead.
// A kind with no job row (never queued, or reaped after a week) is absent.
func (s *Store) EnrichmentJobs(ctx context.Context, scoutID string, kinds []string) (map[string]string, error) {
	keys := make([]string, len(kinds))
	for i, k := range kinds {
		keys[i] = k + ":" + scoutID
	}
	rows, err := s.Pool.Query(ctx, `SELECT DISTINCT ON (kind) kind, status FROM jobs WHERE dedupe_key = ANY($1) ORDER BY kind, id DESC`, keys)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := map[string]string{}
	for rows.Next() {
		var k, st string
		if err := rows.Scan(&k, &st); err != nil {
			return nil, err
		}
		out[k] = st
	}
	return out, rows.Err()
}

// ScoutEventsChannel is the Postgres NOTIFY channel for scout progress.
const ScoutEventsChannel = "scout_events"

const scoutCols = `id::text, player_id, time_class, max_games, status, progress, message, error, games_up_to, report, created_at, updated_at, finished_at`

func scanScout(row pgx.Row) (Scout, error) {
	var s Scout
	err := row.Scan(&s.ID, &s.PlayerID, &s.TimeClass, &s.MaxGames, &s.Status, &s.Progress, &s.Message, &s.Error,
		&s.GamesUpTo, &s.Report, &s.CreatedAt, &s.UpdatedAt, &s.FinishedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return s, ErrNotFound
	}
	return s, err
}

// RecentScout finds a live or finished scout with the same filters created
// within the window: POST /scouts is idempotent over that window.
func RecentScout(ctx context.Context, db DB, playerID int64, timeClass string, maxGames int, window time.Duration) (Scout, error) {
	return scanScout(db.QueryRow(ctx, `SELECT `+scoutCols+` FROM scouts
		WHERE player_id = $1 AND time_class = $2 AND max_games = $3 AND status <> 'failed'
		  AND created_at > now() - $4::interval
		ORDER BY created_at DESC LIMIT 1`, playerID, timeClass, maxGames, fmt.Sprintf("%d seconds", int(window.Seconds()))))
}

// CreateScout inserts a queued scout.
func CreateScout(ctx context.Context, db DB, playerID int64, timeClass string, maxGames int, userID *int64) (Scout, error) {
	return scanScout(db.QueryRow(ctx, `INSERT INTO scouts (player_id, time_class, max_games, user_id)
		VALUES ($1, $2, $3, $4) RETURNING `+scoutCols, playerID, timeClass, maxGames, userID))
}

func (s *Store) Scout(ctx context.Context, id string) (Scout, error) {
	return scanScout(s.Pool.QueryRow(ctx, `SELECT `+scoutCols+` FROM scouts WHERE id::text = $1`, id))
}

// LatestReport returns the newest finished scout for a player.
func (s *Store) LatestReport(ctx context.Context, playerID int64) (Scout, error) {
	return scanScout(s.Pool.QueryRow(ctx, `SELECT `+scoutCols+` FROM scouts
		WHERE player_id = $1 AND status = 'done' ORDER BY finished_at DESC LIMIT 1`, playerID))
}

// UpdateScout sets status, progress and message, and notifies listeners.
func UpdateScout(ctx context.Context, db DB, id, status string, progress float64, msg string) error {
	_, err := db.Exec(ctx, `UPDATE scouts SET status = $2, progress = $3, message = $4, updated_at = now() WHERE id::text = $1`,
		id, status, progress, msg)
	if err != nil {
		return err
	}
	_, err = db.Exec(ctx, `SELECT pg_notify($1, $2)`, ScoutEventsChannel, id)
	return err
}

// FinishScout stores the report snapshot (the read model), the manifest of
// games it was built from, and marks it done.
func FinishScout(ctx context.Context, db DB, id string, report []byte, gamesUpTo *time.Time, gameIDs []int64) error {
	_, err := db.Exec(ctx, `UPDATE scouts SET status = 'done', progress = 1, message = 'Report ready', report = $2,
		games_up_to = $3, finished_at = now(), updated_at = now() WHERE id::text = $1`, id, report, gamesUpTo)
	if err != nil {
		return err
	}
	if _, err := db.Exec(ctx, `INSERT INTO scout_games (scout_id, game_id) SELECT $1::uuid, unnest($2::bigint[]) ON CONFLICT DO NOTHING`,
		id, gameIDs); err != nil {
		return err
	}
	_, err = db.Exec(ctx, `SELECT pg_notify($1, $2)`, ScoutEventsChannel, id)
	return err
}

// FailScout marks a scout failed with a user-facing reason.
func FailScout(ctx context.Context, db DB, id, reason string) error {
	_, err := db.Exec(ctx, `UPDATE scouts SET status = 'failed', error = $2, message = $2, updated_at = now(), finished_at = now() WHERE id::text = $1`, id, reason)
	if err != nil {
		return err
	}
	_, err = db.Exec(ctx, `SELECT pg_notify($1, $2)`, ScoutEventsChannel, id)
	return err
}
