package sources

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/resilience"
)

// ChessCom fetches games from the Chess.com published-data API, which serves
// one JSON archive per month. Archives are read newest first until enough
// games are collected or games get older than Since.
type ChessCom struct {
	BaseURL string
	Client  *resilience.Client
	lane    chan struct{}
}

func NewChessCom(baseURL, userAgent string) *ChessCom {
	c := resilience.NewClient(PlatformChessCom, userAgent)
	// Chess.com rate-limits parallel requests; keep it serial like Lichess.
	return &ChessCom{BaseURL: strings.TrimRight(baseURL, "/"), Client: c, lane: make(chan struct{}, 1)}
}

func (c *ChessCom) Platform() string { return PlatformChessCom }

func (c *ChessCom) getJSON(ctx context.Context, u string, out any) error {
	select {
	case c.lane <- struct{}{}:
	case <-ctx.Done():
		return ctx.Err()
	}
	defer func() { <-c.lane }()
	resp, err := c.Client.Do(ctx, func(ctx context.Context) (*http.Request, error) {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
		if err != nil {
			return nil, err
		}
		req.Header.Set("Accept", "application/json")
		return req, nil
	})
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	return json.NewDecoder(resp.Body).Decode(out)
}

type chessComSide struct {
	Username string `json:"username"`
	Rating   int    `json:"rating"`
	Result   string `json:"result"`
}

type chessComGame struct {
	URL         string       `json:"url"`
	PGN         string       `json:"pgn"`
	TimeControl string       `json:"time_control"`
	EndTime     int64        `json:"end_time"`
	Rated       bool         `json:"rated"`
	TimeClass   string       `json:"time_class"`
	Rules       string       `json:"rules"`
	UUID        string       `json:"uuid"`
	White       chessComSide `json:"white"`
	Black       chessComSide `json:"black"`
}

func (g chessComGame) toGame() (Game, bool) {
	if g.Rules != "chess" || g.PGN == "" {
		return Game{}, false
	}
	pg := SplitPGN(g.PGN)
	if len(pg) == 0 {
		return Game{}, false
	}
	if fen, ok := pg[0].Tags["SetUp"]; ok && fen == "1" {
		return Game{}, false // custom start position
	}
	sans, clocks := parseMovetext(pg[0].Movetext)
	if len(sans) == 0 {
		return Game{}, false
	}
	id := g.UUID
	if id == "" {
		id = g.URL[strings.LastIndex(g.URL, "/")+1:]
	}
	out := Game{
		Platform:    PlatformChessCom,
		ExternalID:  id,
		URL:         g.URL,
		Rated:       g.Rated,
		TimeClass:   g.TimeClass,
		TimeControl: g.TimeControl,
		PlayedAt:    time.Unix(g.EndTime, 0).UTC(),
		White:       Side{Username: g.White.Username, Rating: g.White.Rating},
		Black:       Side{Username: g.Black.Username, Rating: g.Black.Rating},
		Result:      pg[0].Tags["Result"],
		Termination: g.termination(pg[0].Tags["Termination"]),
		SAN:         sans,
		ClocksCS:    clocks,
	}
	if out.TimeClass == "daily" {
		out.TimeClass = TimeCorrespondence
	}
	return out, true
}

func (g chessComGame) termination(text string) string {
	switch strings.ToLower(strings.TrimSpace(text)) {
	case "", "normal", "?", "-", "unknown", "unterminated":
	default:
		return text
	}
	for _, result := range []string{g.White.Result, g.Black.Result} {
		switch result {
		case "checkmated":
			return "checkmate"
		case "timeout":
			return "timeout"
		case "resigned":
			return "resignation"
		case "agreed":
			return "draw by agreement"
		case "repetition":
			return "draw by repetition"
		case "stalemate":
			return "stalemate"
		case "insufficient":
			return "insufficient material"
		case "timevsinsufficient":
			return "draw" // A flag fall without mating material is a draw.
		case "abandoned":
			return "abandoned"
		case "50move":
			return "drawn by 50-move rule"
		}
	}
	return text
}

// FetchGames walks monthly archives from newest to oldest.
func (c *ChessCom) FetchGames(ctx context.Context, username string, opt FetchOptions, emit func(Game) error) error {
	user := strings.ToLower(username)
	var arch struct {
		Archives []string `json:"archives"`
	}
	if err := c.getJSON(ctx, fmt.Sprintf("%s/pub/player/%s/games/archives", c.BaseURL, url.PathEscape(user)), &arch); err != nil {
		return err
	}
	count := 0
	resuming := opt.Cursor != ""
	for i := len(arch.Archives) - 1; i >= 0; i-- {
		if err := ctx.Err(); err != nil {
			return err
		}
		if resuming {
			if arch.Archives[i] == opt.Cursor {
				resuming = false
			}
			continue
		}
		// Archive URLs end in /YYYY/MM; skip whole months older than Since.
		if !opt.AllHistory && !opt.Since.IsZero() {
			if end, ok := archiveMonthEnd(arch.Archives[i]); ok && !end.After(opt.Since) {
				return nil
			}
		}
		var month struct {
			Games []chessComGame `json:"games"`
		}
		if err := c.getJSON(ctx, arch.Archives[i], &month); err != nil {
			return err
		}
		// Each archive is oldest-first; emit newest first.
		for j := len(month.Games) - 1; j >= 0; j-- {
			if err := ctx.Err(); err != nil {
				return err
			}
			cg := month.Games[j]
			if !opt.AllHistory && !opt.Since.IsZero() && !time.Unix(cg.EndTime, 0).After(opt.Since) {
				continue
			}
			g, ok := cg.toGame()
			if !ok {
				continue
			}
			if opt.TimeClass != "" && opt.TimeClass != "all" && g.TimeClass != opt.TimeClass {
				continue
			}
			if err := emit(g); err != nil {
				return err
			}
			count++
			if !opt.AllHistory && count >= opt.Max {
				return nil
			}
		}
		if opt.Checkpoint != nil {
			if err := opt.Checkpoint(arch.Archives[i]); err != nil {
				return err
			}
		}
	}
	if resuming {
		return fmt.Errorf("archive checkpoint no longer available")
	}
	return nil
}

func archiveMonthEnd(u string) (time.Time, bool) {
	parts := strings.Split(strings.TrimRight(u, "/"), "/")
	if len(parts) < 2 {
		return time.Time{}, false
	}
	t, err := time.Parse("2006/01", parts[len(parts)-2]+"/"+parts[len(parts)-1])
	if err != nil {
		return time.Time{}, false
	}
	return t.AddDate(0, 1, 0), true
}

// CurrentRatings returns the player's Chess.com ratings per time class.
func (c *ChessCom) CurrentRatings(ctx context.Context, username string) (map[string]int, error) {
	var stats map[string]json.RawMessage
	if err := c.getJSON(ctx, fmt.Sprintf("%s/pub/player/%s/stats", c.BaseURL, url.PathEscape(strings.ToLower(username))), &stats); err != nil {
		return nil, err
	}
	out := map[string]int{}
	for key, tc := range map[string]string{"chess_bullet": TimeBullet, "chess_blitz": TimeBlitz, "chess_rapid": TimeRapid, "chess_daily": TimeCorrespondence} {
		raw, ok := stats[key]
		if !ok {
			continue
		}
		var s struct {
			Last struct {
				Rating int `json:"rating"`
			} `json:"last"`
		}
		if json.Unmarshal(raw, &s) == nil && s.Last.Rating > 0 {
			out[tc] = s.Last.Rating
		}
	}
	return out, nil
}
