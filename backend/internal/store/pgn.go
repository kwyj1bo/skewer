package store

import (
	"context"
	"fmt"
	"strings"
	"time"
)

// pgnEscape makes a value safe inside a PGN tag ("..." with \ and " escaped).
func pgnEscape(s string) string {
	s = strings.ReplaceAll(s, `\`, `\\`)
	s = strings.ReplaceAll(s, `"`, `\"`)
	return strings.Map(func(r rune) rune {
		if r == '\n' || r == '\r' {
			return ' '
		}
		return r
	}, s)
}

// ScoutPGN writes the games of a report's manifest as one PGN file, newest
// first. With ids, only those games (and only if they are in the manifest).
func (s *Store) ScoutPGN(ctx context.Context, scoutID string, ids []int64) (string, int, error) {
	q := `SELECT g.id, g.url, g.played_at, w.username, b.username, g.white_rating, g.black_rating, g.result,
	             g.time_control, g.eco, g.opening, g.termination,
	             coalesce((SELECT string_agg(m.move_san, ' ' ORDER BY m.ply) FROM game_moves m WHERE m.game_id = g.id), '')
	      FROM scout_games sg JOIN games g ON g.id = sg.game_id
	      JOIN players w ON w.id = g.white_id JOIN players b ON b.id = g.black_id
	      WHERE sg.scout_id::text = $1 AND (cardinality($2::bigint[]) = 0 OR g.id = ANY($2))
	      ORDER BY g.played_at DESC`
	if ids == nil {
		ids = []int64{}
	}
	rows, err := s.Pool.Query(ctx, q, scoutID, ids)
	if err != nil {
		return "", 0, err
	}
	defer rows.Close()
	var b strings.Builder
	n := 0
	for rows.Next() {
		var id int64
		var url, white, black, result, tc, eco, opening, term, sans string
		var at time.Time
		var wr, br int
		if err := rows.Scan(&id, &url, &at, &white, &black, &wr, &br, &result, &tc, &eco, &opening, &term, &sans); err != nil {
			return "", 0, err
		}
		tag := func(k, v string) { fmt.Fprintf(&b, "[%s \"%s\"]\n", k, pgnEscape(v)) }
		tag("Event", "Skewer export")
		tag("Site", url)
		tag("Date", at.UTC().Format("2006.01.02"))
		tag("White", white)
		tag("Black", black)
		tag("Result", result)
		if wr > 0 {
			tag("WhiteElo", fmt.Sprint(wr))
		}
		if br > 0 {
			tag("BlackElo", fmt.Sprint(br))
		}
		if tc != "" {
			tag("TimeControl", tc)
		}
		tag("ECO", eco)
		tag("Opening", opening)
		if term != "" {
			tag("Termination", term)
		}
		b.WriteString("\n")
		for i, san := range strings.Fields(sans) {
			if i%2 == 0 {
				fmt.Fprintf(&b, "%d. ", i/2+1)
			}
			b.WriteString(san)
			b.WriteString(" ")
		}
		b.WriteString(result)
		b.WriteString("\n\n")
		n++
	}
	return b.String(), n, rows.Err()
}
