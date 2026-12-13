package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/metrics"
	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/scout"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

var (
	lichessName  = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{1,29}$`)
	chessComName = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{2,24}$`)
)

var uuidRE = regexp.MustCompile(`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$`)

func validUsername(platform, u string) bool {
	switch platform {
	case sources.PlatformLichess:
		return lichessName.MatchString(u)
	case sources.PlatformChessCom:
		return chessComName.MatchString(u)
	case sources.PlatformUpload:
		return len(u) >= 1 && len(u) <= 80 && !strings.ContainsAny(u, "\n\r\t")
	}
	return false
}

type createScoutReq struct {
	Platform  string `json:"platform"`
	Username  string `json:"username"`
	TimeClass string `json:"timeClass"`
	MaxGames  int    `json:"maxGames"`
}

// idempotencyWindow: the same scout requested again within this window
// returns the existing one instead of starting new work.
const idempotencyWindow = 10 * time.Minute

func (s *Server) handleCreateScout(w http.ResponseWriter, r *http.Request) {
	var req createScoutReq
	if err := readJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	req.Username = strings.TrimSpace(req.Username)
	if req.TimeClass == "" {
		req.TimeClass = "all"
	}
	if req.MaxGames == 0 {
		req.MaxGames = 100
	}
	switch {
	case !validUsername(req.Platform, req.Username):
		writeError(w, http.StatusBadRequest, "Enter a valid username for the chosen platform.")
		return
	case !sources.ValidTimeClass(req.TimeClass):
		writeError(w, http.StatusBadRequest, "timeClass must be all, bullet, blitz, rapid, classical or correspondence.")
		return
	case req.MaxGames < 10 || req.MaxGames > s.cfg.MaxGamesPerScout:
		writeError(w, http.StatusBadRequest, fmt.Sprintf("maxGames must be between 10 and %d.", s.cfg.MaxGamesPerScout))
		return
	}

	// Load shedding: refuse new work when the queue is already long.
	if depth, err := queue.Depth(r.Context(), s.store.Pool); err == nil {
		// Only scout jobs count: ML jobs run in a separate worker and must
		// not block new scouts if that worker is slow or down.
		total := 0
		for kind, n := range depth {
			if strings.HasPrefix(kind, "scout.") {
				total += n
			}
		}
		if total >= s.cfg.MaxQueuedJobs {
			w.Header().Set("Retry-After", "30")
			writeError(w, http.StatusServiceUnavailable, "Skewer is busy right now. Please try again in half a minute.")
			return
		}
	}

	var userID *int64
	if u := userFrom(r.Context()); u != nil {
		userID = &u.ID
	}
	var result store.Scout
	created := false
	err := s.store.InTx(r.Context(), func(tx pgx.Tx) error {
		if req.Platform == sources.PlatformUpload {
			if _, err := s.store.PlayerByName(r.Context(), req.Platform, req.Username); err != nil {
				return err
			}
		}
		player, err := store.UpsertPlayer(r.Context(), tx, req.Platform, req.Username)
		if err != nil {
			return err
		}
		// Serialise identical requests so two clicks can't start two scouts.
		key := fmt.Sprintf("%d|%s|%d", player.ID, req.TimeClass, req.MaxGames)
		if _, err := tx.Exec(r.Context(), `SELECT pg_advisory_xact_lock(hashtext($1))`, key); err != nil {
			return err
		}
		existing, err := store.RecentScout(r.Context(), tx, player.ID, req.TimeClass, req.MaxGames, idempotencyWindow)
		if err == nil {
			result = existing
			return nil
		}
		if !errors.Is(err, store.ErrNotFound) {
			return err
		}
		// Rate limit only work that is actually new.
		rk, _ := s.rateKey(r)
		if ok, wait := s.scouts.allow(rk, s.cfg.ScoutsPerHour/60); !ok {
			metrics.RateLimited.WithLabelValues("scouts").Inc()
			return &rateErr{wait}
		}
		sc, err := store.CreateScout(r.Context(), tx, player.ID, req.TimeClass, req.MaxGames, userID)
		if err != nil {
			return err
		}
		if _, err := queue.Enqueue(r.Context(), tx, scout.KindFetch, scout.Payload{ScoutID: sc.ID},
			queue.Options{Priority: 40, DedupeKey: scout.KindFetch + ":" + sc.ID}); err != nil {
			return err
		}
		result, created = sc, true
		return nil
	})
	var re *rateErr
	switch {
	case errors.As(err, &re):
		w.Header().Set("Retry-After", fmt.Sprint(int(re.wait.Seconds())+1))
		writeError(w, http.StatusTooManyRequests, "You have started a lot of scouts. Please wait a few minutes.")
		return
	case errors.Is(err, store.ErrNotFound):
		writeError(w, http.StatusNotFound, "No uploaded games for that player name. Upload a PGN first.")
		return
	case err != nil:
		s.log.Error("create scout", "err", err, "req_id", requestID(r.Context()))
		writeError(w, http.StatusInternalServerError, "Could not start the scout.")
		return
	}
	code := http.StatusOK
	if created {
		code = http.StatusAccepted
	}
	writeJSON(w, code, result)
}

type rateErr struct{ wait time.Duration }

func (e *rateErr) Error() string { return "rate limited" }

func (s *Server) handleGetScout(w http.ResponseWriter, r *http.Request) {
	sc, err := s.store.Scout(r.Context(), r.PathValue("id"))
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "Scout not found.")
		return
	} else if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the scout.")
		return
	}
	if sc.Status != "done" {
		writeJSON(w, http.StatusOK, sc)
		return
	}
	// The report is ready; say how its background enrichments are doing, so
	// the page can tell "still working" from "failed" from "turned off".
	jobs, err := s.store.EnrichmentJobs(r.Context(), sc.ID, []string{scout.KindDeep, scout.KindPatterns})
	if err != nil {
		jobs = map[string]string{}
	}
	writeJSON(w, http.StatusOK, struct {
		store.Scout
		Enrichment  map[string]string `json:"enrichment"`
		DeepEnabled bool              `json:"deepEnabled"`
	}{sc, jobs, s.cfg.DeepDepth > 0})
}

// handleScoutGames lists the games behind a report (its manifest).
func (s *Server) handleScoutGames(w http.ResponseWriter, r *http.Request) {
	sc, err := s.store.Scout(r.Context(), r.PathValue("id"))
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "Scout not found.")
		return
	} else if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the scout.")
		return
	}
	games, err := s.store.ScoutGames(r.Context(), sc.ID, sc.PlayerID)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the games.")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"games": games})
}

// handleScoutPGN downloads the report's games (or the listed ids) as PGN.
func (s *Server) handleScoutPGN(w http.ResponseWriter, r *http.Request) {
	sc, err := s.store.Scout(r.Context(), r.PathValue("id"))
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "Scout not found.")
		return
	} else if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the scout.")
		return
	}
	var ids []int64
	if raw := r.URL.Query().Get("ids"); raw != "" {
		parts := strings.Split(raw, ",")
		if len(parts) > 500 {
			writeError(w, http.StatusBadRequest, "At most 500 games per export.")
			return
		}
		for _, p := range parts {
			id, err := strconv.ParseInt(strings.TrimSpace(p), 10, 64)
			if err != nil || id <= 0 {
				writeError(w, http.StatusBadRequest, "bad game id")
				return
			}
			ids = append(ids, id)
		}
	}
	pgn, n, err := s.store.ScoutPGN(r.Context(), sc.ID, ids)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not build the PGN.")
		return
	}
	w.Header().Set("Content-Type", "application/x-chess-pgn; charset=utf-8")
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="skewer-%s-%d-games.pgn"`, sc.ID[:8], n))
	_, _ = io.WriteString(w, pgn)
}

// handleRequestDeep queues the deep check for a finished scout that does not
// have one yet (reports made before the deep check existed). It is idempotent:
// the job is deduplicated per scout, and a report that has it is left alone.
func (s *Server) handleRequestDeep(w http.ResponseWriter, r *http.Request) {
	sc, err := s.store.Scout(r.Context(), r.PathValue("id"))
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "Scout not found.")
		return
	} else if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the scout.")
		return
	}
	if sc.Status != "done" || len(sc.Report) == 0 {
		writeError(w, http.StatusConflict, "The report is not ready yet.")
		return
	}
	var has struct {
		Deep json.RawMessage `json:"deep"`
	}
	if err := json.Unmarshal(sc.Report, &has); err == nil && len(has.Deep) > 0 && string(has.Deep) != "null" {
		writeJSON(w, http.StatusOK, map[string]any{"queued": false, "done": true})
		return
	}
	if _, err := scout.EnqueueDeep(r.Context(), s.store.Pool, sc.ID); err != nil {
		writeError(w, http.StatusInternalServerError, "Could not queue the deep check.")
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{"queued": true})
}

func (s *Server) handleGetPlayer(w http.ResponseWriter, r *http.Request) {
	p, err := s.store.PlayerByName(r.Context(), r.PathValue("platform"), r.PathValue("username"))
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "Player not scouted yet.")
		return
	} else if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the player.")
		return
	}
	out := map[string]any{"player": p}
	if sc, err := s.store.LatestReport(r.Context(), p.ID); err == nil {
		out["latestScoutId"] = sc.ID
	}
	writeJSON(w, http.StatusOK, out)
}

// handlePlayerMoves is the opponent's "book": what this player has played
// in a position, with counts. The board's opponent mode replies from it.
func (s *Server) handlePlayerMoves(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad player id")
		return
	}
	pos, err := chessx.ParseFEN(r.URL.Query().Get("fen"))
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	tc := r.URL.Query().Get("timeClass")
	if tc != "" && !sources.ValidTimeClass(tc) {
		writeError(w, http.StatusBadRequest, "bad timeClass")
		return
	}
	scoutID := r.URL.Query().Get("scout")
	if scoutID != "" && !uuidRE.MatchString(scoutID) {
		writeError(w, http.StatusBadRequest, "bad scout id")
		return
	}
	moves, err := s.store.MovesAt(r.Context(), id, chessx.HashKey(pos), tc, scoutID)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load moves.")
		return
	}
	total := 0
	for _, m := range moves {
		total += m.Count
	}
	if moves == nil {
		moves = []store.MoveCount{}
	}
	writeJSON(w, http.StatusOK, map[string]any{"hash": fmt.Sprint(chessx.HashKey(pos)), "total": total, "moves": moves})
}

func (s *Server) handleGetPosition(w http.ResponseWriter, r *http.Request) {
	h, err := strconv.ParseInt(r.PathValue("hash"), 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad hash")
		return
	}
	fens, err := s.store.FENs(r.Context(), []int64{h})
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the position.")
		return
	}
	fen, ok := fens[h]
	if !ok {
		writeError(w, http.StatusNotFound, "Unknown position.")
		return
	}
	out := map[string]any{"hash": fmt.Sprint(h), "fen": chessx.FullFEN(fen)}
	if evs, err := s.store.Evals(r.Context(), []int64{h}, 1); err == nil {
		if e, ok := evs[h]; ok {
			out["eval"] = map[string]any{"cp": e.Eval.WhiteCP(), "mate": e.Eval.Mate, "depth": e.Depth, "best": e.BestMove}
		}
	}
	if o, ok := chessx.OpeningAt(h); ok {
		out["opening"] = o
	}
	writeJSON(w, http.StatusOK, out)
}

type analyseReq struct {
	FEN        string `json:"fen"`
	MultiPV    int    `json:"multiPv"`
	MoveTimeMS int    `json:"moveTimeMs"`
}

// AnalysisLine is one engine line with SAN for display.
type AnalysisLine struct {
	Move  string   `json:"move"`
	SAN   string   `json:"san"`
	CP    int      `json:"cp"`
	Mate  *int     `json:"mate,omitempty"`
	PV    []string `json:"pv"`
	PVSAN []string `json:"pvSan"`
	Depth int      `json:"depth"`
}

// handleAnalyse runs the interactive engine pool. Identical concurrent
// requests share one search (singleflight), and results are kept in an LRU.
func (s *Server) handleAnalyse(w http.ResponseWriter, r *http.Request) {
	var req analyseReq
	if err := readJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	pos, err := chessx.ParseFEN(req.FEN)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	if req.MultiPV < 1 {
		req.MultiPV = 1
	}
	if req.MultiPV > 5 {
		req.MultiPV = 5
	}
	if req.MoveTimeMS <= 0 {
		req.MoveTimeMS = s.cfg.InteractiveMS
	}
	if req.MoveTimeMS > 3000 {
		req.MoveTimeMS = 3000
	}
	if len(pos.ValidMoves()) == 0 {
		writeJSON(w, http.StatusOK, map[string]any{"lines": []AnalysisLine{}, "gameOver": pos.Status().String()})
		return
	}
	norm := chessx.NormalizeFEN(pos.String())
	key := fmt.Sprintf("%s|%d|%d", norm, req.MultiPV, req.MoveTimeMS)
	if lines, ok := s.analysisCache.Get(key); ok {
		metrics.EvalCache.WithLabelValues("memory", "hit").Inc()
		writeJSON(w, http.StatusOK, map[string]any{"lines": lines, "cached": true})
		return
	}
	metrics.EvalCache.WithLabelValues("memory", "miss").Inc()
	v, err, _ := s.flight.Do(key, func() (any, error) {
		// The search must not die with the first caller's request.
		ctx, cancel := context.WithTimeout(context.Background(), time.Duration(req.MoveTimeMS)*time.Millisecond+5*time.Second)
		defer cancel()
		lines, err := s.engines.Analyse(ctx, norm, engine.Limits{MoveTimeMS: req.MoveTimeMS, MultiPV: req.MultiPV})
		if err != nil {
			return nil, err
		}
		out := make([]AnalysisLine, 0, len(lines))
		for _, l := range lines {
			al := AnalysisLine{Move: l.Move, CP: l.CP, Mate: l.Mate, PV: l.PV, Depth: l.Depth}
			if plies, err := chessx.ReplayUCI(pos, l.PV); err == nil || len(plies) > 0 {
				for _, p := range plies {
					al.PVSAN = append(al.PVSAN, p.SAN)
				}
				if len(plies) > 0 {
					al.SAN = plies[0].SAN
				}
			}
			out = append(out, al)
		}
		s.analysisCache.Add(key, out)
		if len(lines) > 0 {
			h := chessx.HashKey(pos)
			_ = s.store.PutPosition(context.Background(), h, norm)
			_ = s.store.PutEval(context.Background(), h, store.StoredEval{Eval: lines[0].Eval, Depth: lines[0].Depth, BestMove: lines[0].Move, PV: lines[0].PV, Source: "stockfish"})
		}
		return out, nil
	})
	if err != nil {
		writeError(w, http.StatusServiceUnavailable, "The engine is busy. Try again.")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"lines": v})
}

// handleUpload stores games from a PGN file (for example over-the-board
// games) and lists the players in it, so the user can pick whom to scout.
func (s *Server) handleUpload(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, 5<<20)
	var data []byte
	var err error
	if strings.HasPrefix(r.Header.Get("Content-Type"), "multipart/form-data") {
		f, _, ferr := r.FormFile("file")
		if ferr != nil {
			writeError(w, http.StatusBadRequest, "Attach the PGN as a form field named file.")
			return
		}
		defer f.Close()
		data, err = io.ReadAll(f)
	} else {
		data, err = io.ReadAll(r.Body)
	}
	if err != nil {
		writeError(w, http.StatusRequestEntityTooLarge, "PGN files are limited to 5 MB.")
		return
	}
	games := sources.ParseUploadedPGN(string(data))
	if len(games) == 0 {
		writeError(w, http.StatusBadRequest, "No standard games found in that PGN.")
		return
	}
	if len(games) > 2000 {
		games = games[:2000]
	}
	counts := map[string]int{}
	added := 0
	for _, g := range games {
		var inserted bool
		err := s.store.InTx(r.Context(), func(tx pgx.Tx) error {
			var err error
			_, inserted, err = store.InsertGame(r.Context(), tx, g)
			return err
		})
		if err != nil {
			continue
		}
		if inserted {
			added++
		}
		counts[g.White.Username]++
		counts[g.Black.Username]++
	}
	type pc struct {
		Username string `json:"username"`
		Games    int    `json:"games"`
	}
	players := make([]pc, 0, len(counts))
	for u, n := range counts {
		players = append(players, pc{u, n})
	}
	sort.Slice(players, func(i, j int) bool { return players[i].Games > players[j].Games })
	writeJSON(w, http.StatusOK, map[string]any{"games": len(games), "added": added, "players": players})
}
