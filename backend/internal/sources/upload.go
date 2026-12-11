package sources

import (
	"crypto/sha256"
	"encoding/hex"
	"strconv"
	"strings"
	"time"
)

// ParseUploadedPGN converts a PGN file (for example an over-the-board event
// or a manual Chess.com export) into games. Each game's ID is a hash of its
// tags and moves, so uploading the same file twice adds nothing.
func ParseUploadedPGN(data string) []Game {
	var games []Game
	for _, pg := range SplitPGN(data) {
		if pg.Tags["SetUp"] == "1" || (pg.Tags["Variant"] != "" && !strings.EqualFold(pg.Tags["Variant"], "standard")) {
			continue
		}
		sans := MovetextSANs(pg.Movetext)
		if len(sans) == 0 {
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
		}
		if !strings.HasPrefix(g.URL, "http") {
			g.URL = ""
		}
		if g.TimeControl != "" && g.TimeControl != "?" && g.TimeControl != "-" {
			g.TimeClass = TimeClassFromControl(g.TimeControl)
		} else {
			g.TimeClass = TimeClassical // most PGN uploads are over-the-board games
		}
		if d, err := time.Parse("2006.01.02", pg.Tags["Date"]); err == nil {
			g.PlayedAt = d.UTC()
		} else {
			g.PlayedAt = time.Now().UTC()
		}
		clocks := ClocksFromPGN(pg.Movetext)
		g.ClocksCS = make([]int, len(sans))
		for i := range g.ClocksCS {
			g.ClocksCS[i] = -1
			if i < len(clocks) {
				g.ClocksCS[i] = clocks[i]
			}
		}
		games = append(games, g)
	}
	return games
}

func atoi(s string) int {
	v, _ := strconv.Atoi(strings.TrimSpace(s))
	return v
}
