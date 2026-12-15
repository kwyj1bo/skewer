package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strconv"

	"github.com/kwyj1bo/skewer/apps/api/internal/queue"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

const KindCalibrate = "ml.calibrate"

// handleCalibrateBot upgrades an existing model without importing or fitting it again.
func (s *Server) handleCalibrateBot(w http.ResponseWriter, r *http.Request) {
	family, valid := botFamily(w, r)
	if !valid {
		return
	}
	if family == "maia3" {
		writeError(w, http.StatusConflict, "Maia-3 uses held-out probability calibration, not Stockfish move correction.")
		return
	}
	p, ok := s.playerFromPath(w, r)
	if !ok {
		return
	}
	tc := r.URL.Query().Get("timeClass")
	if tc == "" {
		tc = "all"
	}
	if !sources.ValidTimeClass(tc) {
		writeError(w, http.StatusBadRequest, "bad timeClass")
		return
	}
	b, err := s.store.LatestBotForFamily(r.Context(), p.ID, tc, family)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusConflict, "Train an opponent model before calibration.")
		return
	}
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not load the opponent model.")
		return
	}
	var m struct {
		Calibration savedCalibration `json:"calibration"`
	}
	if json.Unmarshal(b.Metrics, &m) == nil && m.Calibration.current(b, s.engines.Version()) {
		writeJSON(w, http.StatusOK, map[string]any{"queued": false, "status": m.Calibration.Status})
		return
	}
	rk, _ := s.rateKey(r)
	if ok, wait := s.scouts.allow(rk, s.cfg.ScoutsPerHour/60); !ok {
		w.Header().Set("Retry-After", strconv.Itoa(int(wait.Seconds())+1))
		writeError(w, http.StatusTooManyRequests, "Too many calibration requests. Please wait a few minutes.")
		return
	}
	tx, err := s.store.Pool.Begin(r.Context())
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not queue calibration.")
		return
	}
	defer tx.Rollback(r.Context())
	id, err := queue.Enqueue(r.Context(), tx, KindCalibrate, map[string]any{"playerId": p.ID, "modelId": b.ID, "timeClass": tc},
		queue.Options{Priority: 70, DedupeKey: fmt.Sprintf("ml.calibrate:%d:v1", b.ID), MaxAttempts: 3})
	if err == nil && id != 0 {
		_, err = tx.Exec(r.Context(), `UPDATE bot_models SET metrics=jsonb_set(metrics,'{calibration}',
		 jsonb_build_object('version',1,'status','queued','policyVersion','quality-v1','modelSha256',sha256)) WHERE id=$1`, b.ID)
	}
	if err == nil {
		err = tx.Commit(r.Context())
	}
	if err != nil {
		writeError(w, http.StatusInternalServerError, "Could not queue calibration.")
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{"queued": id != 0, "status": "queued", "modelId": b.ID})
}

type savedCalibration struct {
	Version       int    `json:"version"`
	PolicyVersion string `json:"policyVersion"`
	Status        string `json:"status"`
	ModelSHA      string `json:"modelSha256"`
	ModelID       int64  `json:"modelId"`
	PlayerID      int64  `json:"playerId"`
	TimeClass     string `json:"timeClass"`
	Engine        struct {
		Name           string `json:"name"`
		RootNodes      int    `json:"rootNodes"`
		CandidateNodes int    `json:"candidateNodes"`
		Threads        int    `json:"threads"`
		HashMB         int    `json:"hashMb"`
	} `json:"engine"`
	Parameters *struct {
		Penalty *float64 `json:"penalty"`
	} `json:"parameters"`
	Phases map[string]struct {
		Penalty *float64 `json:"penalty"`
	} `json:"phases"`
	Test *struct {
		Positions int `json:"positions"`
		Games     int `json:"games"`
	} `json:"test"`
}

func (c savedCalibration) current(b store.Bot, engineName string) bool {
	if c.Version != 1 || c.PolicyVersion != "quality-v1" || c.ModelSHA != b.SHA256 || c.ModelID != b.ID || c.PlayerID != b.PlayerID || c.TimeClass != b.TimeClass {
		return false
	}
	if c.Status == "insufficient" {
		return true
	}
	for _, phase := range c.Phases {
		if phase.Penalty == nil || *phase.Penalty < 0 || *phase.Penalty > 64 {
			return false
		}
	}
	validEngine := c.Engine.Name == engineName && c.Engine.RootNodes == 60000 && c.Engine.CandidateNodes == 180000 && c.Engine.Threads == 1 && c.Engine.HashMB == 16
	validPenalty := c.Parameters != nil && c.Parameters.Penalty != nil && *c.Parameters.Penalty >= 0 && *c.Parameters.Penalty <= 64
	validTest := c.Test != nil && c.Test.Positions >= 24 && c.Test.Games >= 12
	return (c.Status == "ready" || c.Status == "limited") && validEngine && validPenalty && validTest
}
