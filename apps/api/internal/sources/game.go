// Package sources defines the normalised game every upstream (Lichess,
// Chess.com, uploaded PGN) is converted into.
package sources

import (
	"context"
	"iter"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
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
	AllHistory bool               // explicitly traverse all available supported public games
	Cursor     string             // provider checkpoint, inclusive when resuming a stream
	Checkpoint func(string) error // called only after games have been persisted
	TimeClass  string             // "all" or one time class
	Max        int                // stop after this many games
	Since      time.Time          // only games that ended after this (zero = no limit)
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

// ClocksFromPGN returns one clock per mainline ply, or -1 when unknown.
func ClocksFromPGN(movetext string) []int {
	_, clocks := parseMovetext(movetext)
	return clocks
}

// TimeClassFromControl estimates the class from the first stage using the
// Lichess rule: estimated duration = base + 40 * increment (seconds).
func TimeClassFromControl(tc string) string {
	if tc == "" || tc == "-" {
		return TimeCorrespondence
	}
	if strings.HasPrefix(tc, "1/") {
		return TimeCorrespondence // "1/86400" daily
	}
	base, inc, ok := firstStageSeconds(tc)
	if !ok {
		return ""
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

// BaseSeconds returns the first stage's starting clock (0 if unknown or daily).
func BaseSeconds(tc string) int {
	base, _, ok := firstStageSeconds(tc)
	if !ok {
		return 0
	}
	return base
}

func firstStageSeconds(tc string) (base, inc int, ok bool) {
	stage, _, _ := strings.Cut(tc, ":")
	if moves, clock, found := strings.Cut(stage, "/"); found {
		n, err := strconv.Atoi(moves)
		if err != nil || n <= 1 {
			return 0, 0, false
		}
		stage = clock
	}
	baseText, incText, hasInc := strings.Cut(stage, "+")
	base, err := strconv.Atoi(baseText)
	if err != nil || base < 0 {
		return 0, 0, false
	}
	if hasInc {
		inc, err = strconv.Atoi(incText)
		if err != nil || inc < 0 {
			return 0, 0, false
		}
	}
	return base, inc, true
}

// MovetextSANs pulls SAN moves out of PGN movetext, skipping move numbers,
// comments, variations, NAGs and the result token.
func MovetextSANs(movetext string) []string {
	sans, _ := parseMovetext(movetext)
	return sans
}

func parseMovetext(movetext string) ([]string, []int) {
	var sans []string
	var clocks []int
	depthComment, depthVar := 0, 0
	tok := strings.Builder{}
	comment := strings.Builder{}
	setClock := func() {
		if depthVar == 0 && len(clocks) > 0 {
			if match := clkRe.FindStringSubmatch(comment.String()); match != nil {
				clocks[len(clocks)-1] = ParseClockCS(match[1])
			}
		}
		comment.Reset()
	}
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
			clocks = append(clocks, -1)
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
				if depthComment == 0 {
					setClock()
				}
			}
		case depthComment > 0:
			comment.WriteRune(r)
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
	return sans, clocks
}

// SplitPGN splits a PGN file into header tags and movetext per game.
func SplitPGN(data string) []PGNGame {
	var games []PGNGame
	for game := range pgnGames(strings.Lines(data)) {
		games = append(games, game)
	}
	return games
}

// pgnGames scans lines lazily so callers can stop before parsing the whole file.
func pgnGames(lines iter.Seq[string]) iter.Seq[PGNGame] {
	return func(yield func(PGNGame) bool) {
		cur := PGNGame{Tags: map[string]string{}}
		var mt strings.Builder
		inMoves := false
		push := func() bool {
			if len(cur.Tags) > 0 || mt.Len() > 0 {
				cur.Movetext = strings.TrimSpace(mt.String())
				if !yield(cur) {
					return false
				}
			}
			cur = PGNGame{Tags: map[string]string{}}
			mt.Reset()
			inMoves = false
			return true
		}
		for line := range lines {
			trimmed := strings.TrimSpace(line)
			if strings.HasPrefix(trimmed, "[") && strings.HasSuffix(trimmed, "]") && !strings.HasPrefix(trimmed, "[%") {
				if inMoves {
					if !push() {
						return
					}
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
			mt.WriteString(strings.TrimSuffix(strings.TrimSuffix(line, "\n"), "\r"))
			mt.WriteByte('\n')
		}
		push()
	}
}

// PGNGame is one game split out of a PGN file.
type PGNGame struct {
	Tags     map[string]string
	Movetext string
}
