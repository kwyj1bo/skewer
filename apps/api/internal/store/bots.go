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
	HasHistoricalPolicy bool            `json:"hasHistoricalPolicy"`
	ID                  int64           `json:"id"`
	TimeClass           string          `json:"timeClass"`
	PlayerID            int64           `json:"playerId"`
	BaseModel           string          `json:"baseModel"`
	Personal            bool            `json:"personal"`
	Games               int             `json:"games"`
	Positions           int             `json:"positions"`
	Temperature         float64         `json:"temperature"`
	SHA256              string          `json:"sha256"`
	Metrics             json.RawMessage `json:"metrics"`
	CreatedAt           time.Time       `json:"createdAt"`
}

// BotJob is the state of the newest bot job for a player: bot.fetch while
// their games download, then ml.bot while the model trains.
type BotJob struct {
	FullHistory bool            `json:"fullHistory"`
	Kind        string          `json:"kind"`
	Status      string          `json:"status"`
	Error       *string         `json:"error,omitempty"`
	UpdatedAt   time.Time       `json:"updatedAt"`
	Progress    json.RawMessage `json:"progress,omitempty"`
}

func (s *Store) LatestBot(ctx context.Context, playerID int64, timeClass ...string) (Bot, error) {
	tc := "all"
	if len(timeClass) > 0 && timeClass[0] != "" {
		tc = timeClass[0]
	}
	return s.LatestBotForFamily(ctx, playerID, tc, "")
}

func (s *Store) LatestBotForFamily(ctx context.Context, playerID int64, tc, family string) (Bot, error) {
	if tc == "" {
		tc = "all"
	}
	var b Bot
	err := s.Pool.QueryRow(ctx, `SELECT id, player_id, time_class, base_model, personal, games, positions, temperature, sha256, metrics, created_at, historical_policy IS NOT NULL
		FROM bot_models WHERE player_id = $1 AND time_class=$2
		AND ($3='' OR ($3='maia3' AND base_model LIKE 'maia3-%') OR ($3='resnet' AND base_model NOT LIKE 'maia3-%'))
		ORDER BY created_at DESC,id DESC LIMIT 1`, playerID, tc, family).
		Scan(&b.ID, &b.PlayerID, &b.TimeClass, &b.BaseModel, &b.Personal, &b.Games, &b.Positions, &b.Temperature, &b.SHA256, &b.Metrics, &b.CreatedAt, &b.HasHistoricalPolicy)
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

func (s *Store) IsMaiaBot(ctx context.Context, id int64) (bool, error) {
	var maia bool
	err := s.Pool.QueryRow(ctx, `SELECT base_model LIKE 'maia3-%' FROM bot_models WHERE id=$1`, id).Scan(&maia)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, ErrNotFound
	}
	return maia, err
}

func (s *Store) LatestBotJob(ctx context.Context, playerID int64, timeClass ...string) (BotJob, error) {
	tc := "all"
	if len(timeClass) > 0 && timeClass[0] != "" {
		tc = timeClass[0]
	}
	return s.LatestBotJobForFamily(ctx, playerID, tc, "")
}

func (s *Store) LatestBotJobForFamily(ctx context.Context, playerID int64, tc, family string) (BotJob, error) {
	if tc == "" {
		tc = "all"
	}
	var j BotJob
	err := s.Pool.QueryRow(ctx, `SELECT kind, status, last_error, updated_at, coalesce((payload->>'fullHistory')::boolean,false),payload->'progress' FROM jobs
		WHERE kind IN ('bot.fetch', 'ml.bot') AND (payload->>'playerId')::bigint = $1 AND coalesce(nullif(payload->>'timeClass',''),'all')=$2
		AND ($3='' OR coalesce(payload->>'modelFamily','resnet')=$3) ORDER BY id DESC LIMIT 1`, playerID, tc, family).
		Scan(&j.Kind, &j.Status, &j.Error, &j.UpdatedAt, &j.FullHistory, &j.Progress)
	if errors.Is(err, pgx.ErrNoRows) {
		return j, ErrNotFound
	}
	return j, err
}

func (s *Store) LatestCalibrationJob(ctx context.Context, modelID int64) (BotJob, error) {
	var j BotJob
	err := s.Pool.QueryRow(ctx, `SELECT kind,status,last_error,updated_at FROM jobs
		WHERE kind='ml.calibrate' AND payload->>'modelId'=($1::bigint)::text ORDER BY id DESC LIMIT 1`, modelID).
		Scan(&j.Kind, &j.Status, &j.Error, &j.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return j, ErrNotFound
	}
	return j, err
}

// PhaseErrorRates returns, per game phase, the share of the player's moves
// that were mistakes or blunders, from their newest finished scout of that
// exact time class. Empty scope means an all-class report, with no fallback.
func (s *Store) PhaseErrorRates(ctx context.Context, playerID int64, timeClass string) (map[string]float64, error) {
	if timeClass == "" {
		timeClass = "all"
	}
	var raw []byte
	err := s.Pool.QueryRow(ctx, `SELECT report->'phases' FROM scouts
		WHERE player_id = $1 AND time_class = $2 AND status = 'done' AND report ? 'phases'
		ORDER BY finished_at DESC LIMIT 1`, playerID, timeClass).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	var phases []struct {
		Phase        string  `json:"phase"`
		Moves        int     `json:"moves"`
		ErrorsPer100 float64 `json:"errorsPer100"`
	}
	if err := json.Unmarshal(raw, &phases); err != nil {
		return nil, err
	}
	out := map[string]float64{}
	for _, ph := range phases {
		if ph.Moves >= 30 {
			out[ph.Phase] = ph.ErrorsPer100 / 100
		}
	}
	return out, nil
}

// TrainingMoves counts the moves a bot would train on: the player's moves in
// games of the time class (all classes if empty), skipping moves made with
// under 20 s left, as the trainer does.
func (s *Store) TrainingMoves(ctx context.Context, playerID int64, timeClass string) (int, error) {
	var n int
	err := s.Pool.QueryRow(ctx, `SELECT count(*) FROM game_moves gm JOIN games g ON g.id = gm.game_id
		WHERE gm.mover_id = $1 AND ($2 IN ('', 'all') OR g.time_class = $2) AND (gm.clock_cs IS NULL OR gm.clock_cs >= 2000)`,
		playerID, timeClass).Scan(&n)
	return n, err
}

// BotCoverage reports persisted supported games, not private or excluded variants.
type BotCoverage struct {
	TimeClass    string `json:"timeClass"`
	FullHistory  bool   `json:"fullHistory"`
	Complete     bool   `json:"complete"`
	FetchedGames int    `json:"fetchedGames"`
	NewGames     int    `json:"newGames"`
}

func (s *Store) BotCoverage(ctx context.Context, playerID int64, tc string) (BotCoverage, error) {
	if tc == "" {
		tc = "all"
	}
	var c BotCoverage
	err := s.Pool.QueryRow(ctx, `SELECT time_class,full_history,complete,fetched_games,new_games
        FROM bot_fetch_runs WHERE player_id=$1 AND time_class=$2 ORDER BY job_id DESC LIMIT 1`, playerID, tc).
		Scan(&c.TimeClass, &c.FullHistory, &c.Complete, &c.FetchedGames, &c.NewGames)
	return c, err
}
