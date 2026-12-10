// Package sources defines the normalised game every upstream (Lichess,
// Chess.com, uploaded PGN) is converted into.
package sources

import (
	"context"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/kwyj1bo/skewer/backend/internal/chessx"
)

const (
	PlatformLichess  = "lichess"
	PlatformChessCom = "chesscom"
	PlatformUpload   = "upload"
)

// TimeClass values shared by all sources.
const (
	TimeBullet         = "bullet"
	TimeBlitz          = "blitz"
	TimeRapid          = "rapid"
	TimeClassical      = "classical"
	TimeCorrespondence = "correspondence"
)

// ValidTimeClass reports whether s is a known time class or "all".
func ValidTimeClass(s string) bool {
	switch s {
	case "all", TimeBullet, TimeBlitz, TimeRapid, TimeClassical, TimeCorrespondence:
		return true
	}
	return false
}

type Side struct {
	Username string
	Rating   int
}

// Game is one finished standard-chess game from any source.
type Game struct {
	Platform    string
	ExternalID  string
	URL         string
	Rated       bool
	TimeClass   string
	TimeControl string // e.g. "300+3"
	PlayedAt    time.Time
	White       Side
	Black       Side
	Result      string // "1-0", "0-1", "1/2-1/2"
	Termination string
	SAN         []string
	// ClocksCS[i] is the mover's remaining time after ply i+1, in
	// centiseconds; -1 when unknown.
	ClocksCS []int
	// SourceEvals[i] is the upstream engine eval after ply i+1 (nil if none).
	SourceEvals []*chessx.Eval
}

// FetchOptions selects games to fetch.
type FetchOptions struct {
	TimeClass string    // "all" or one time class
	Max       int       // stop after this many games
	Since     time.Time // only games that ended after this (zero = no limit)
}

// Fetcher streams a player's games, newest first.
type Fetcher interface {
	Platform() string
	FetchGames(ctx context.Context, username string, opt FetchOptions, emit func(Game) error) error
	// CurrentRatings returns the player's current rating per time class.
	CurrentRatings(ctx context.Context, username string) (map[string]int, error)
}

var clkRe = regexp.MustCompile(`\[%clk\s+([0-9:.]+)\]`)

// ParseClockCS parses "h:mm:ss(.f)" or "m:ss" into centiseconds.
func ParseClockCS(s string) int {
	parts := strings.Split(s, ":")
	var secs float64
	for _, p := range parts {
		v, err := strconv.ParseFloat(p, 64)
		if err != nil {
			return -1
		}
		secs = secs*60 + v
	}
	return int(secs*100 + 0.5)
}

// ClocksFromPGN extracts [%clk] annotations in move order.
func ClocksFromPGN(movetext string) []int {
	m := clkRe.FindAllStringSubmatch(movetext, -1)
	out := make([]int, 0, len(m))
	for _, x := range m {
		out = append(out, ParseClockCS(x[1]))
	}
	return out
}

// TimeClassFromControl estimates the class from "base+inc" using the
// Lichess rule: estimated duration = base + 40 * increment (seconds).
func TimeClassFromControl(tc string) string {
	if tc == "" || tc == "-" {
		return TimeCorrespondence
	}
	if strings.Contains(tc, "/") {
		return TimeCorrespondence // "1/86400" daily
	}
	base, inc := 0, 0
	parts := strings.SplitN(tc, "+", 2)
	base, _ = strconv.Atoi(parts[0])
	if len(parts) == 2 {
		inc, _ = strconv.Atoi(parts[1])
	}
	est := base + 40*inc
	switch {
	case est < 180:
		return TimeBullet
	case est < 480:
		return TimeBlitz
	case est < 1500:
		return TimeRapid
	default:
		return TimeClassical
	}
}

// BaseSeconds returns the starting clock of a "base+inc" control (0 if unknown).
func BaseSeconds(tc string) int {
	parts := strings.SplitN(tc, "+", 2)
	v, err := strconv.Atoi(parts[0])
	if err != nil {
		return 0
	}
	return v
}

// MovetextSANs pulls SAN moves out of PGN movetext, skipping move numbers,
// comments, variations, NAGs and the result token.
func MovetextSANs(movetext string) []string {
	var sans []string
	depthComment, depthVar := 0, 0
	tok := strings.Builder{}
	flush := func() {
		t := tok.String()
		tok.Reset()
		if t == "" || depthComment > 0 || depthVar > 0 {
			return
		}
		if strings.HasPrefix(t, "$") {
			return
		}
		switch t {
		case "1-0", "0-1", "1/2-1/2", "*":
			return
		}
		// Strip move numbers like "12." or "12..." glued to a move.
		i := 0
		for i < len(t) && (t[i] >= '0' && t[i] <= '9') {
			i++
		}
		for i < len(t) && t[i] == '.' {
			i++
		}
		t = t[i:]
		t = strings.TrimRight(t, "!?")
		if t != "" {
			sans = append(sans, t)
		}
	}
	for _, r := range movetext {
		switch {
		case r == '{':
			flush()
			depthComment++
		case r == '}':
			if depthComment > 0 {
				depthComment--
			}
		case depthComment > 0:
		case r == '(':
			flush()
			depthVar++
		case r == ')':
			flush()
			if depthVar > 0 {
				depthVar--
			}
		case r == ' ' || r == '\n' || r == '\r' || r == '\t':
			flush()
		default:
			tok.WriteRune(r)
		}
	}
	flush()
	return sans
}

// SplitPGN splits a PGN file into header tags and movetext per game.
func SplitPGN(data string) []PGNGame {
	var games []PGNGame
	cur := PGNGame{Tags: map[string]string{}}
	var mt strings.Builder
	inMoves := false
	push := func() {
		if len(cur.Tags) > 0 || mt.Len() > 0 {
			cur.Movetext = strings.TrimSpace(mt.String())
			games = append(games, cur)
		}
		cur = PGNGame{Tags: map[string]string{}}
		mt.Reset()
		inMoves = false
	}
	for _, line := range strings.Split(strings.ReplaceAll(data, "\r\n", "\n"), "\n") {
		trimmed := strings.TrimSpace(line)
		if strings.HasPrefix(trimmed, "[") && strings.HasSuffix(trimmed, "]") && !strings.HasPrefix(trimmed, "[%") {
			if inMoves {
				push()
			}
			inner := trimmed[1 : len(trimmed)-1]
			if sp := strings.IndexByte(inner, ' '); sp > 0 {
				key := inner[:sp]
				val := strings.Trim(strings.TrimSpace(inner[sp+1:]), `"`)
				cur.Tags[key] = val
			}
			continue
		}
		if trimmed == "" {
			continue
		}
		inMoves = true
		mt.WriteString(line)
		mt.WriteByte('\n')
	}
	push()
	return games
}

// PGNGame is one game split out of a PGN file.
type PGNGame struct {
	Tags     map[string]string
	Movetext string
}
