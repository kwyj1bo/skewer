// Package store is the repository layer: every SQL statement Skewer runs
// against its core tables lives here, behind plain Go types.
package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
)

// ErrNotFound is returned when a row does not exist.
var ErrNotFound = errors.New("not found")

// DB is satisfied by *pgxpool.Pool and pgx.Tx.
type DB interface {
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
	SendBatch(ctx context.Context, b *pgx.Batch) pgx.BatchResults
	CopyFrom(ctx context.Context, table pgx.Identifier, cols []string, src pgx.CopyFromSource) (int64, error)
}

type Store struct {
	Pool *pgxpool.Pool
}

func New(pool *pgxpool.Pool) *Store { return &Store{Pool: pool} }

// InTx runs fn in a transaction.
func (s *Store) InTx(ctx context.Context, fn func(tx pgx.Tx) error) error {
	return pgx.BeginFunc(ctx, s.Pool, fn)
}

// ---------- players ----------

type Player struct {
	ID       int64          `json:"id"`
	Platform string         `json:"platform"`
	Username string         `json:"username"`
	Ratings  map[string]int `json:"ratings"`
}

func usernameKey(u string) string { return strings.ToLower(strings.TrimSpace(u)) }

// UpsertPlayer returns the player, creating it if needed.
func UpsertPlayer(ctx context.Context, db DB, platform, username string) (Player, error) {
	p := Player{Platform: platform, Username: strings.TrimSpace(username)}
	var raw []byte
	err := db.QueryRow(ctx, `
		INSERT INTO players (platform, username, username_key) VALUES ($1, $2, $3)
		ON CONFLICT (platform, username_key) DO UPDATE SET username = players.username
		RETURNING id, username, ratings`, platform, p.Username, usernameKey(username)).Scan(&p.ID, &p.Username, &raw)
	if err != nil {
		return p, err
	}
	_ = json.Unmarshal(raw, &p.Ratings)
	return p, nil
}

func (s *Store) PlayerByID(ctx context.Context, id int64) (Player, error) {
	var p Player
	var raw []byte
	err := s.Pool.QueryRow(ctx, `SELECT id, platform, username, ratings FROM players WHERE id = $1`, id).
		Scan(&p.ID, &p.Platform, &p.Username, &raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return p, ErrNotFound
	}
	_ = json.Unmarshal(raw, &p.Ratings)
	return p, err
}

func (s *Store) PlayerByName(ctx context.Context, platform, username string) (Player, error) {
	var p Player
	var raw []byte
	err := s.Pool.QueryRow(ctx, `SELECT id, platform, username, ratings FROM players WHERE platform = $1 AND username_key = $2`,
		platform, usernameKey(username)).Scan(&p.ID, &p.Platform, &p.Username, &raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return p, ErrNotFound
	}
	_ = json.Unmarshal(raw, &p.Ratings)
	return p, err
}

func (s *Store) SetRatings(ctx context.Context, id int64, ratings map[string]int) error {
	b, _ := json.Marshal(ratings)
	_, err := s.Pool.Exec(ctx, `UPDATE players SET ratings = $2 WHERE id = $1`, id, b)
	return err
}

// FetchWatermark returns the newest stored game time for the player and time
// class, and how many games of that class are stored.
func (s *Store) FetchWatermark(ctx context.Context, playerID int64, timeClass string) (time.Time, int, error) {
	var newest *time.Time
	_ = s.Pool.QueryRow(ctx, `SELECT newest_game_at FROM player_fetches WHERE player_id = $1 AND time_class = $2`, playerID, timeClass).Scan(&newest)
	var count int
	q := `SELECT count(*) FROM games WHERE (white_id = $1 OR black_id = $1)`
	args := []any{playerID}
	if timeClass != "all" {
		q += ` AND time_class = $2`
		args = append(args, timeClass)
	}
	if err := s.Pool.QueryRow(ctx, q, args...).Scan(&count); err != nil {
		return time.Time{}, 0, err
	}
	if newest == nil {
		return time.Time{}, count, nil
	}
	return *newest, count, nil
}

func (s *Store) SetWatermark(ctx context.Context, playerID int64, timeClass string, newest time.Time) error {
	_, err := s.Pool.Exec(ctx, `
		INSERT INTO player_fetches (player_id, time_class, newest_game_at, fetched_at) VALUES ($1, $2, $3, now())
		ON CONFLICT (player_id, time_class) DO UPDATE
		SET newest_game_at = GREATEST(player_fetches.newest_game_at, EXCLUDED.newest_game_at), fetched_at = now()`,
		playerID, timeClass, newest)
	return err
}

// ---------- games ----------

// InsertGame stores a game with its positions, moves and any evals that came
// with it. It is idempotent: a game already stored is skipped (inserted=false).
func InsertGame(ctx context.Context, tx pgx.Tx, g sources.Game) (id int64, inserted bool, err error) {
	return insertGame(ctx, tx, g, false)
}

// InsertGameStrict rejects incomplete replays and verifies existing stored games.
// A successful result always identifies a complete persisted game.
func InsertGameStrict(ctx context.Context, tx pgx.Tx, g sources.Game) (id int64, inserted bool, err error) {
	return insertGame(ctx, tx, g, true)
}

func insertGame(ctx context.Context, tx pgx.Tx, g sources.Game, strict bool) (id int64, inserted bool, err error) {
	plies, err := chessx.ReplaySAN(g.SAN)
	if err != nil {
		// Keep the legal prefix; a corrupt tail should not lose the game.
		if strict || len(plies) < 2 {
			return 0, false, fmt.Errorf("replay %s/%s: %w", g.Platform, g.ExternalID, err)
		}
	}
	if g.Result != "1-0" && g.Result != "0-1" && g.Result != "1/2-1/2" {
		if strict {
			return 0, false, fmt.Errorf("game %s/%s has unknown result %q", g.Platform, g.ExternalID, g.Result)
		}
		return 0, false, nil // unfinished or unknown result
	}
	if strict && len(plies) == 0 {
		return 0, false, fmt.Errorf("game %s/%s has no moves", g.Platform, g.ExternalID)
	}
	white, err := UpsertPlayer(ctx, tx, g.Platform, orUnknown(g.White.Username))
	if err != nil {
		return 0, false, err
	}
	black, err := UpsertPlayer(ctx, tx, g.Platform, orUnknown(g.Black.Username))
	if err != nil {
		return 0, false, err
	}
	op := chessx.ClassifyOpening(plies)
	sans := make([]string, len(plies))
	for i, p := range plies {
		sans[i] = p.SAN
	}
	err = tx.QueryRow(ctx, `
		INSERT INTO games (platform, external_id, url, rated, time_class, time_control, played_at,
		                   white_id, black_id, white_rating, black_rating, result, termination,
		                   eco, opening, plies, moves_san)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17)
		ON CONFLICT (platform, external_id) DO NOTHING
		RETURNING id`,
		g.Platform, g.ExternalID, g.URL, g.Rated, g.TimeClass, g.TimeControl, g.PlayedAt,
		white.ID, black.ID, g.White.Rating, g.Black.Rating, g.Result, g.Termination,
		op.ECO, op.Name, len(plies), strings.Join(sans, " ")).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		if strict {
			return existingCompleteGame(ctx, tx, g, strings.Join(sans, " "), len(plies))
		}
		return 0, false, nil
	}
	if err != nil {
		return 0, false, err
	}

	// Positions: one row per distinct hash.
	b := &pgx.Batch{}
	seen := map[int64]bool{}
	addPos := func(h int64, fen string) {
		if !seen[h] {
			seen[h] = true
			b.Queue(`INSERT INTO positions (hash, fen) VALUES ($1, $2) ON CONFLICT DO NOTHING`, h, fen)
		}
	}
	for _, p := range plies {
		addPos(p.HashBefore, p.FENBefore)
		addPos(p.HashAfter, p.FENAfter)
	}
	// Evals that came with the game (Lichess server analysis).
	for i, e := range g.SourceEvals {
		if e == nil || i >= len(plies) {
			continue
		}
		b.Queue(`INSERT INTO evals (hash, depth, cp, mate, source) VALUES ($1, 18, $2, $3, 'lichess')
			ON CONFLICT (hash) DO NOTHING`, plies[i].HashAfter, e.WhiteCP(), e.Mate)
	}
	if err := tx.SendBatch(ctx, b).Close(); err != nil {
		return 0, false, err
	}

	rows := make([][]any, len(plies))
	for i, p := range plies {
		mover := black.ID
		if p.WhiteMoved {
			mover = white.ID
		}
		var clock *int
		if i < len(g.ClocksCS) && g.ClocksCS[i] >= 0 {
			c := g.ClocksCS[i]
			clock = &c
		}
		rows[i] = []any{id, int16(p.Index), p.HashBefore, p.HashAfter, p.UCI, p.SAN, p.WhiteMoved, mover, clock, string(p.Phase)}
	}
	_, err = tx.CopyFrom(ctx, pgx.Identifier{"game_moves"},
		[]string{"game_id", "ply", "hash_before", "hash_after", "move_uci", "move_san", "white_moved", "mover_id", "clock_cs", "phase"},
		pgx.CopyFromRows(rows))
	if err != nil {
		return 0, false, err
	}
	return id, true, nil
}

func orUnknown(s string) string {
	if strings.TrimSpace(s) == "" {
		return "Anonymous"
	}
	return s
}

// Move is one stored ply.
type Move struct {
	Ply        int    `json:"ply"`
	HashBefore int64  `json:"-"`
	HashAfter  int64  `json:"-"`
	UCI        string `json:"uci"`
	SAN        string `json:"san"`
	WhiteMoved bool   `json:"whiteMoved"`
	MoverID    int64  `json:"-"`
	ClockCS    *int   `json:"clockCs,omitempty"`
	Phase      string `json:"phase"`
}

// Game is a stored game with its moves.
type Game struct {
	ID          int64     `json:"id"`
	Platform    string    `json:"platform"`
	ExternalID  string    `json:"externalId"`
	URL         string    `json:"url"`
	Rated       bool      `json:"rated"`
	TimeClass   string    `json:"timeClass"`
	TimeControl string    `json:"timeControl"`
	PlayedAt    time.Time `json:"playedAt"`
	WhiteID     int64     `json:"whiteId"`
	BlackID     int64     `json:"blackId"`
	WhiteName   string    `json:"white"`
	BlackName   string    `json:"black"`
	WhiteRating int       `json:"whiteRating"`
	BlackRating int       `json:"blackRating"`
	Result      string    `json:"result"`
	Termination string    `json:"termination"`
	ECO         string    `json:"eco"`
	Opening     string    `json:"opening"`
	Moves       []Move    `json:"moves,omitempty"`
}

// RecentGames loads a player's latest games (with moves), newest first.
func (s *Store) RecentGames(ctx context.Context, playerID int64, timeClass string, limit int) ([]Game, error) {
	q := `SELECT g.id, g.platform, g.external_id, g.url, g.rated, g.time_class, g.time_control, g.played_at,
	             g.white_id, g.black_id, w.username, b.username, g.white_rating, g.black_rating,
	             g.result, g.termination, g.eco, g.opening
	      FROM games g JOIN players w ON w.id = g.white_id JOIN players b ON b.id = g.black_id
	      WHERE (g.white_id = $1 OR g.black_id = $1)`
	args := []any{playerID}
	if timeClass != "" && timeClass != "all" {
		q += ` AND g.time_class = $2`
		args = append(args, timeClass)
	}
	q += fmt.Sprintf(` ORDER BY g.played_at DESC LIMIT %d`, limit)
	rows, err := s.Pool.Query(ctx, q, args...)
	if err != nil {
		return nil, err
	}
	var games []Game
	idx := map[int64]int{}
	for rows.Next() {
		var g Game
		if err := rows.Scan(&g.ID, &g.Platform, &g.ExternalID, &g.URL, &g.Rated, &g.TimeClass, &g.TimeControl, &g.PlayedAt,
			&g.WhiteID, &g.BlackID, &g.WhiteName, &g.BlackName, &g.WhiteRating, &g.BlackRating,
			&g.Result, &g.Termination, &g.ECO, &g.Opening); err != nil {
			rows.Close()
			return nil, err
		}
		idx[g.ID] = len(games)
		games = append(games, g)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if len(games) == 0 {
		return games, nil
	}
	ids := make([]int64, len(games))
	for i, g := range games {
		ids[i] = g.ID
	}
	mrows, err := s.Pool.Query(ctx, `SELECT game_id, ply, hash_before, hash_after, move_uci, move_san, white_moved, mover_id, clock_cs, phase
		FROM game_moves WHERE game_id = ANY($1) ORDER BY game_id, ply`, ids)
	if err != nil {
		return nil, err
	}
	defer mrows.Close()
	for mrows.Next() {
		var gid int64
		var m Move
		if err := mrows.Scan(&gid, &m.Ply, &m.HashBefore, &m.HashAfter, &m.UCI, &m.SAN, &m.WhiteMoved, &m.MoverID, &m.ClockCS, &m.Phase); err != nil {
			return nil, err
		}
		g := &games[idx[gid]]
		g.Moves = append(g.Moves, m)
	}
	return games, mrows.Err()
}

// ---------- positions and evals ----------

// FENs returns normalised FENs for hashes.
func (s *Store) FENs(ctx context.Context, hashes []int64) (map[int64]string, error) {
	rows, err := s.Pool.Query(ctx, `SELECT hash, fen FROM positions WHERE hash = ANY($1)`, hashes)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make(map[int64]string, len(hashes))
	for rows.Next() {
		var h int64
		var f string
		if err := rows.Scan(&h, &f); err != nil {
			return nil, err
		}
		out[h] = f
	}
	return out, rows.Err()
}

// PutPosition stores a position seen outside a game (for example on the board).
func (s *Store) PutPosition(ctx context.Context, hash int64, fen string) error {
	_, err := s.Pool.Exec(ctx, `INSERT INTO positions (hash, fen) VALUES ($1, $2) ON CONFLICT DO NOTHING`, hash, fen)
	return err
}

// StoredEval is a cached engine evaluation.
type StoredEval struct {
	Eval     chessx.Eval
	Depth    int
	BestMove string
	PV       []string
	Source   string
}

// Evals returns cached evals with at least minDepth (Lichess server evals
// always count) for the hashes.
func (s *Store) Evals(ctx context.Context, hashes []int64, minDepth int) (map[int64]StoredEval, error) {
	rows, err := s.Pool.Query(ctx, `SELECT hash, depth, cp, mate, coalesce(best_move, ''), coalesce(pv, ''), source FROM evals
		WHERE hash = ANY($1) AND (depth >= $2 OR source = 'lichess')`, hashes, minDepth)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make(map[int64]StoredEval, len(hashes))
	for rows.Next() {
		var h int64
		var e StoredEval
		var pv string
		if err := rows.Scan(&h, &e.Depth, &e.Eval.CP, &e.Eval.Mate, &e.BestMove, &pv, &e.Source); err != nil {
			return nil, err
		}
		if pv != "" {
			e.PV = strings.Fields(pv)
		}
		out[h] = e
	}
	return out, rows.Err()
}

// PutEval caches an eval, replacing a shallower one (or a Lichess eval that
// has no best move).
func (s *Store) PutEval(ctx context.Context, hash int64, e StoredEval) error {
	var best *string
	if e.BestMove != "" {
		best = &e.BestMove
	}
	_, err := s.Pool.Exec(ctx, `
		INSERT INTO evals (hash, depth, cp, mate, best_move, pv, source) VALUES ($1,$2,$3,$4,$5,$6,$7)
		ON CONFLICT (hash) DO UPDATE SET depth = EXCLUDED.depth, cp = EXCLUDED.cp, mate = EXCLUDED.mate,
			best_move = EXCLUDED.best_move, pv = EXCLUDED.pv, source = EXCLUDED.source, created_at = now()
		WHERE evals.depth < EXCLUDED.depth OR (evals.best_move IS NULL AND EXCLUDED.best_move IS NOT NULL)`,
		hash, e.Depth, e.Eval.WhiteCP(), e.Eval.Mate, best, strings.Join(e.PV, " "), e.Source)
	return err
}

// ---------- mistakes ----------

type Mistake struct {
	GameID     int64
	Ply        int
	MoverID    int64
	HashBefore int64
	Judgement  string
	WinDrop    float64
	PlayedUCI  string
	BestUCI    string
	Phase      string
	ClockCS    *int
}

// ReplaceMistakes rewrites the judged moves of the given games for a mover.
func (s *Store) ReplaceMistakes(ctx context.Context, moverID int64, gameIDs []int64, ms []Mistake) error {
	return s.InTx(ctx, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `DELETE FROM mistakes WHERE mover_id = $1 AND game_id = ANY($2)`, moverID, gameIDs); err != nil {
			return err
		}
		rows := make([][]any, len(ms))
		for i, m := range ms {
			var best *string
			if m.BestUCI != "" {
				b := m.BestUCI
				best = &b
			}
			rows[i] = []any{m.GameID, int16(m.Ply), m.MoverID, m.HashBefore, m.Judgement, float32(m.WinDrop), m.PlayedUCI, best, m.Phase, m.ClockCS}
		}
		_, err := tx.CopyFrom(ctx, pgx.Identifier{"mistakes"},
			[]string{"game_id", "ply", "mover_id", "hash_before", "judgement", "win_drop", "played_uci", "best_uci", "phase", "clock_cs"},
			pgx.CopyFromRows(rows))
		return err
	})
}

// ---------- opponent moves (the "book") ----------

type MoveCount struct {
	UCI    string    `json:"uci"`
	SAN    string    `json:"san"`
	Count  int       `json:"count"`
	Score  float64   `json:"score"` // the player's score in games with this move
	LastAt time.Time `json:"lastPlayed"`
}

// MovesAt returns what a player played in a position, most frequent first.
//
// With a scoutID, only the games of that report count (its manifest), so the
// practice board and opening explorer agree with the report's numbers.
func (s *Store) MovesAt(ctx context.Context, playerID, hash int64, timeClass, scoutID string) ([]MoveCount, error) {
	q := `SELECT m.move_uci, min(m.move_san), count(*),
	             avg(CASE WHEN g.result = '1/2-1/2' THEN 0.5
	                      WHEN (g.result = '1-0') = m.white_moved THEN 1 ELSE 0 END),
	             max(g.played_at)
	      FROM game_moves m JOIN games g ON g.id = m.game_id
	      WHERE m.mover_id = $1 AND m.hash_before = $2`
	args := []any{playerID, hash}
	if timeClass != "" && timeClass != "all" {
		args = append(args, timeClass)
		q += fmt.Sprintf(` AND g.time_class = $%d`, len(args))
	}
	if scoutID != "" {
		args = append(args, scoutID)
		q += fmt.Sprintf(` AND m.game_id IN (SELECT game_id FROM scout_games WHERE scout_id::text = $%d)`, len(args))
	}
	q += ` GROUP BY m.move_uci ORDER BY count(*) DESC, max(g.played_at) DESC`
	rows, err := s.Pool.Query(ctx, q, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []MoveCount
	for rows.Next() {
		var mc MoveCount
		if err := rows.Scan(&mc.UCI, &mc.SAN, &mc.Count, &mc.Score, &mc.LastAt); err != nil {
			return nil, err
		}
		out = append(out, mc)
	}
	return out, rows.Err()
}
