package sources

import (
	"crypto/sha256"
	"encoding/hex"
	"iter"
	"strconv"
	"strings"
	"time"
)

// ParseUploadedPGN converts a PGN file (for example an over-the-board event
// or a manual Chess.com export) into games. Each game's ID is a hash of its
// tags and moves, so uploading the same file twice adds nothing.
func ParseUploadedPGN(data string) []Game {
	return parseUploadedPGN(strings.Lines(data))
}

func parseUploadedPGN(lines iter.Seq[string]) []Game {
	var games []Game
	for pg := range pgnGames(lines) {
		if pg.Tags["SetUp"] == "1" || (pg.Tags["Variant"] != "" && !strings.EqualFold(pg.Tags["Variant"], "standard")) {
			continue
		}
		sans, clocks := parseMovetext(pg.Movetext)
		if len(sans) == 0 || len(sans) > 1000 {
			continue
		}
		sum := sha256.Sum256([]byte(pg.Tags["White"] + "|" + pg.Tags["Black"] + "|" + pg.Tags["Date"] + "|" + strings.Join(sans, " ")))
		g := Game{
			Platform:    PlatformUpload,
			ExternalID:  hex.EncodeToString(sum[:12]),
			URL:         pg.Tags["Site"],
			Rated:       true,
			TimeControl: pg.Tags["TimeControl"],
			White:       Side{Username: pg.Tags["White"], Rating: atoi(pg.Tags["WhiteElo"])},
			Black:       Side{Username: pg.Tags["Black"], Rating: atoi(pg.Tags["BlackElo"])},
			Result:      pg.Tags["Result"],
			Termination: pg.Tags["Termination"],
			SAN:         sans,
			ClocksCS:    clocks,
		}
		if !strings.HasPrefix(g.URL, "http") {
			g.URL = ""
		}
		g.TimeClass = TimeClassical // most PGN uploads are over-the-board games
		if g.TimeControl != "" && g.TimeControl != "?" && g.TimeControl != "-" {
			if tc := TimeClassFromControl(g.TimeControl); tc != "" {
				g.TimeClass = tc
			}
		}
		if d, err := time.Parse("2006.01.02", pg.Tags["Date"]); err == nil {
			g.PlayedAt = d.UTC()
		} else {
			g.PlayedAt = time.Now().UTC()
		}
		games = append(games, g)
		if len(games) >= 2000 {
			break
		}
	}
	return games
}

func atoi(s string) int {
	v, _ := strconv.Atoi(strings.TrimSpace(s))
	return v
}
