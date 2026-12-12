package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

// EngineLine is one stored principal variation, scored from White's view.
type EngineLine struct {
	Move  string   `json:"move"`
	CP    int      `json:"cp"`
	Mate  *int     `json:"mate,omitempty"`
	PV    []string `json:"pv"`
	Depth int      `json:"depth"`
}

// Lines returns cached multi-line analysis computed with exactly these
// settings, or ErrNotFound.
func (s *Store) Lines(ctx context.Context, hash int64, depth, multiPV int, engine string) ([]EngineLine, error) {
	var raw []byte
	err := s.Pool.QueryRow(ctx, `SELECT lines FROM position_lines WHERE hash = $1 AND depth = $2 AND multipv = $3 AND engine = $4`,
		hash, depth, multiPV, engine).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	var out []EngineLine
	return out, json.Unmarshal(raw, &out)
}

// PutLines caches multi-line analysis. A repeat write keeps the first answer.
func (s *Store) PutLines(ctx context.Context, hash int64, depth, multiPV int, engine string, lines []EngineLine) error {
	raw, err := json.Marshal(lines)
	if err != nil {
		return err
	}
	_, err = s.Pool.Exec(ctx, `INSERT INTO position_lines (hash, depth, multipv, engine, lines) VALUES ($1,$2,$3,$4,$5)
		ON CONFLICT DO NOTHING`, hash, depth, multiPV, engine, raw)
	return err
}

// SetReportKey writes one top-level key of a finished report in place, so
// workers that fill different keys (patterns, deep) never overwrite each other.
func SetReportKey(ctx context.Context, db DB, scoutID, key string, value any) error {
	raw, err := json.Marshal(value)
	if err != nil {
		return err
	}
	_, err = db.Exec(ctx, `UPDATE scouts SET report = jsonb_set(report, ARRAY[$2::text], $3::jsonb), updated_at = now()
		WHERE id::text = $1 AND report IS NOT NULL`, scoutID, key, raw)
	return err
}
