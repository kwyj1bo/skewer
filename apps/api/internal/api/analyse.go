package api

import (
	"context"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
	"github.com/kwyj1bo/skewer/apps/api/internal/engine"
	"github.com/kwyj1bo/skewer/apps/api/internal/metrics"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

type analyseReq struct {
	FEN         string   `json:"fen"`
	MultiPV     int      `json:"multiPv"`
	MoveTimeMS  int      `json:"moveTimeMs"`
	SearchMoves []string `json:"searchMoves"`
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
	req.SearchMoves, err = engine.ValidateSearchMoves(pos, req.SearchMoves)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	maxPV := 5
	if len(req.SearchMoves) > 0 {
		maxPV = len(req.SearchMoves)
	}
	if req.MultiPV < 1 {
		req.MultiPV = 1
	}
	if req.MultiPV > maxPV {
		req.MultiPV = maxPV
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
	key := fmt.Sprintf("%s|%d|%d|%s", norm, req.MultiPV, req.MoveTimeMS, strings.Join(req.SearchMoves, ","))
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
		lines, err := s.engines.Analyse(ctx, norm, engine.Limits{
			MoveTimeMS: req.MoveTimeMS, MultiPV: req.MultiPV, SearchMoves: req.SearchMoves,
		})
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
		// A restricted best move is not the position's best move overall.
		if len(lines) > 0 && len(req.SearchMoves) == 0 {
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
