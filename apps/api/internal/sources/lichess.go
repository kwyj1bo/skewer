package sources

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strings"

	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/resilience"
)

// Lichess fetches games from the Lichess API.
// Lichess asks clients to make one request at a time, so all calls go
// through a single-lane semaphore.
type Lichess struct {
	BaseURL string
	Client  *resilience.Client
	Token   string // optional personal token for higher limits
	lane    chan struct{}
}

func NewLichess(baseURL, userAgent, token string) *Lichess {
	c := resilience.NewClient(PlatformLichess, userAgent)
	return &Lichess{BaseURL: strings.TrimRight(baseURL, "/"), Client: c, Token: token, lane: make(chan struct{}, 1)}
}

func (l *Lichess) Platform() string { return PlatformLichess }

func (l *Lichess) acquire(ctx context.Context) error {
	select {
	case l.lane <- struct{}{}:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

func (l *Lichess) release() { <-l.lane }

type lichessPlayer struct {
	User struct {
		Name string `json:"name"`
		ID   string `json:"id"`
	} `json:"user"`
	Rating int `json:"rating"`
}

type lichessGame struct {
	ID         string `json:"id"`
	Rated      bool   `json:"rated"`
	Variant    string `json:"variant"`
	Speed      string `json:"speed"`
	Status     string `json:"status"`
	CreatedAt  int64  `json:"createdAt"`
	LastMoveAt int64  `json:"lastMoveAt"`
	Winner     string `json:"winner"`
	Moves      string `json:"moves"`
	Clocks     []int  `json:"clocks"`
	Clock      *struct {
		Initial   int `json:"initial"`
		Increment int `json:"increment"`
	} `json:"clock"`
	Players struct {
		White lichessPlayer `json:"white"`
		Black lichessPlayer `json:"black"`
	} `json:"players"`
	Analysis []struct {
		Eval *int `json:"eval"`
		Mate *int `json:"mate"`
	} `json:"analysis"`
}

func (g lichessGame) toGame() (Game, bool) {
	if g.Variant != "" && g.Variant != "standard" && g.Variant != "fromPosition" {
		return Game{}, false
	}
	if g.Variant == "fromPosition" || g.Moves == "" {
		return Game{}, false
	}
	switch g.Status {
	case "created", "started", "aborted", "noStart", "unknownFinish":
		return Game{}, false
	}
	out := Game{
		Platform:    PlatformLichess,
		ExternalID:  g.ID,
		URL:         "https://lichess.org/" + g.ID,
		Rated:       g.Rated,
		TimeClass:   g.Speed,
		PlayedAt:    time.UnixMilli(g.LastMoveAt).UTC(),
		White:       Side{Username: g.Players.White.User.Name, Rating: g.Players.White.Rating},
		Black:       Side{Username: g.Players.Black.User.Name, Rating: g.Players.Black.Rating},
		Termination: g.Status,
		SAN:         strings.Fields(g.Moves),
	}
	if out.TimeClass == "ultraBullet" {
		out.TimeClass = TimeBullet
	}
	if g.Clock != nil {
		out.TimeControl = fmt.Sprintf("%d+%d", g.Clock.Initial, g.Clock.Increment)
	}
	switch g.Winner {
	case "white":
		out.Result = "1-0"
	case "black":
		out.Result = "0-1"
	default:
		out.Result = "1/2-1/2"
	}
	// Lichess "clocks" lists remaining centiseconds after each ply.
	out.ClocksCS = make([]int, len(out.SAN))
	for i := range out.ClocksCS {
		out.ClocksCS[i] = -1
		if i < len(g.Clocks) {
			out.ClocksCS[i] = g.Clocks[i]
		}
	}
	if len(g.Analysis) > 0 {
		out.SourceEvals = make([]*chessx.Eval, len(out.SAN))
		for i, a := range g.Analysis {
			if i >= len(out.SAN) {
				break
			}
			switch {
			case a.Mate != nil && *a.Mate == 0:
				// Mate on the board. After ply i+1 Black is to move when
				// i+1 is odd, so Black is the side that got mated.
				cp := -1000
				if (i+1)%2 == 1 {
					cp = 1000
				}
				out.SourceEvals[i] = &chessx.Eval{CP: cp}
			case a.Mate != nil:
				m := *a.Mate
				out.SourceEvals[i] = &chessx.Eval{Mate: &m}
			case a.Eval != nil:
				out.SourceEvals[i] = &chessx.Eval{CP: *a.Eval}
			}
		}
	}
	return out, true
}

// FetchGames streams the player's games as NDJSON, newest first.
func (l *Lichess) FetchGames(ctx context.Context, username string, opt FetchOptions, emit func(Game) error) error {
	if err := l.acquire(ctx); err != nil {
		return err
	}
	defer l.release()
	q := url.Values{}
	if !opt.AllHistory {
		q.Set("max", fmt.Sprint(opt.Max))
	}
	if opt.Cursor != "" {
		q.Set("until", opt.Cursor)
	}
	q.Set("moves", "true")
	q.Set("clocks", "true")
	q.Set("evals", "true")
	q.Set("opening", "false") // Skewer names openings itself
	q.Set("finished", "true")
	switch opt.TimeClass {
	case "", "all":
		q.Set("perfType", "ultraBullet,bullet,blitz,rapid,classical,correspondence")
	case TimeBullet:
		q.Set("perfType", "ultraBullet,bullet")
	default:
		q.Set("perfType", opt.TimeClass)
	}
	if !opt.AllHistory && !opt.Since.IsZero() {
		q.Set("since", fmt.Sprint(opt.Since.UnixMilli()+1))
	}
	u := fmt.Sprintf("%s/api/games/user/%s?%s", l.BaseURL, url.PathEscape(username), q.Encode())
	resp, err := l.Client.Do(ctx, func(ctx context.Context) (*http.Request, error) {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
		if err != nil {
			return nil, err
		}
		req.Header.Set("Accept", "application/x-ndjson")
		if l.Token != "" {
			req.Header.Set("Authorization", "Bearer "+l.Token)
		}
		return req, nil
	})
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	sc := bufio.NewScanner(resp.Body)
	sc.Buffer(make([]byte, 0, 1<<20), 8<<20)
	for sc.Scan() {
		if err := ctx.Err(); err != nil {
			return err
		}
		line := sc.Bytes()
		if len(line) == 0 {
			continue
		}
		var lg lichessGame
		if err := json.Unmarshal(line, &lg); err != nil {
			return fmt.Errorf("decode lichess game: %w", err)
		}
		g, ok := lg.toGame()
		if !ok {
			continue
		}
		if err := emit(g); err != nil {
			return err
		}
		if opt.Checkpoint != nil && lg.CreatedAt > 0 {
			if err := opt.Checkpoint(fmt.Sprint(lg.CreatedAt + 1)); err != nil {
				return err
			}
		}
	}
	return sc.Err()
}

// CurrentRatings returns the player's Lichess ratings per speed.
func (l *Lichess) CurrentRatings(ctx context.Context, username string) (map[string]int, error) {
	if err := l.acquire(ctx); err != nil {
		return nil, err
	}
	defer l.release()
	u := fmt.Sprintf("%s/api/user/%s", l.BaseURL, url.PathEscape(username))
	resp, err := l.Client.Do(ctx, func(ctx context.Context) (*http.Request, error) {
		return http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
	})
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	var body struct {
		Perfs map[string]struct {
			Rating int  `json:"rating"`
			Games  int  `json:"games"`
			Prov   bool `json:"prov"`
		} `json:"perfs"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		return nil, err
	}
	out := map[string]int{}
	for _, tc := range []string{TimeBullet, TimeBlitz, TimeRapid, TimeClassical, TimeCorrespondence} {
		if p, ok := body.Perfs[tc]; ok && p.Games > 0 {
			out[tc] = p.Rating
		}
	}
	return out, nil
}
