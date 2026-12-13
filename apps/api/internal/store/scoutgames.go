package store

import (
	"context"
	"time"
)

// ScoutGame is one row of a report's game list, from the player's side.
type ScoutGame struct {
	ID          int64     `json:"id"`
	URL         string    `json:"url"`
	PlayedAt    time.Time `json:"playedAt"`
	Color       string    `json:"color"`
	Opponent    string    `json:"opponent"`
	OppRating   int       `json:"opponentRating"`
	Rating      int       `json:"rating"`
	Result      string    `json:"result"` // win, draw or loss for the player
	Termination string    `json:"termination"`
	Opening     string    `json:"opening"`
	ECO         string    `json:"eco"`
	TimeControl string    `json:"timeControl"`
	Plies       int       `json:"plies"`
}

// ScoutGames lists the games in a report's manifest, newest first.
func (s *Store) ScoutGames(ctx context.Context, scoutID string, playerID int64) ([]ScoutGame, error) {
	rows, err := s.Pool.Query(ctx, `
		SELECT g.id, g.url, g.played_at, g.white_id = $2, w.username, b.username, g.white_rating, g.black_rating,
		       g.result, g.termination, g.opening, g.eco, g.time_control,
		       (SELECT count(*) FROM game_moves m WHERE m.game_id = g.id)
		FROM scout_games sg JOIN games g ON g.id = sg.game_id
		JOIN players w ON w.id = g.white_id JOIN players b ON b.id = g.black_id
		WHERE sg.scout_id::text = $1
		ORDER BY g.played_at DESC`, scoutID, playerID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []ScoutGame{}
	for rows.Next() {
		var g ScoutGame
		var white bool
		var wn, bn, result string
		var wr, br int
		if err := rows.Scan(&g.ID, &g.URL, &g.PlayedAt, &white, &wn, &bn, &wr, &br, &result, &g.Termination,
			&g.Opening, &g.ECO, &g.TimeControl, &g.Plies); err != nil {
			return nil, err
		}
		g.Color, g.Opponent, g.Rating, g.OppRating = "black", wn, br, wr
		if white {
			g.Color, g.Opponent, g.Rating, g.OppRating = "white", bn, wr, br
		}
		switch {
		case result == "1/2-1/2":
			g.Result = "draw"
		case (result == "1-0") == white:
			g.Result = "win"
		default:
			g.Result = "loss"
		}
		out = append(out, g)
	}
	return out, rows.Err()
}
