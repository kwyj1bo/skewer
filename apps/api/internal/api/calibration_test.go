package api

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

func TestCalibrationQueuesExactScopedModel(t *testing.T) {
	ts, s := newTestServer(t, nil)
	ctx := context.Background()
	for _, platform := range []string{sources.PlatformChessCom, sources.PlatformLichess} {
		p, err := store.UpsertPlayer(ctx, s.store.Pool, platform, "calibrate-me")
		if err != nil {
			t.Fatal(err)
		}
		var modelID int64
		err = s.store.Pool.QueryRow(ctx, `INSERT INTO bot_models(player_id,base_model,personal,games,positions,temperature,onnx,sha256,metrics,time_class)
  VALUES($1,'base-1900',true,100,3000,1,'','hash','{}','rapid') RETURNING id`, p.ID).Scan(&modelID)
		if err != nil {
			t.Fatal(err)
		}
		path := fmt.Sprintf("%s/api/players/%d/bot/calibrate", ts.URL, p.ID)
		resp, _ := postJSON(t, path+"?timeClass=blitz", nil)
		if resp.StatusCode != http.StatusConflict {
			t.Fatalf("wrong scope: %d", resp.StatusCode)
		}
		resp, _ = postJSON(t, path+"?timeClass=invalid", nil)
		if resp.StatusCode != http.StatusBadRequest {
			t.Fatalf("invalid scope: %d", resp.StatusCode)
		}
		resp, first := postJSON(t, path+"?timeClass=rapid", nil)
		if resp.StatusCode != http.StatusAccepted || first["queued"] != true || first["modelId"] != float64(modelID) {
			t.Fatalf("queue: %d %v", resp.StatusCode, first)
		}
		resp, second := postJSON(t, path+"?timeClass=rapid", nil)
		if resp.StatusCode != http.StatusAccepted || second["queued"] != false {
			t.Fatalf("dedupe: %d %v", resp.StatusCode, second)
		}
		job, err := s.store.LatestCalibrationJob(ctx, modelID)
		if err != nil || job.Status != "queued" || job.Kind != KindCalibrate {
			t.Fatalf("job: %+v %v", job, err)
		}
		if _, err = s.store.LatestCalibrationJob(ctx, modelID+1000); err != store.ErrNotFound {
			t.Fatalf("cross model: %v", err)
		}
		profile := map[string]any{"version": 1, "status": "ready", "modelSha256": "hash", "policyVersion": "quality-v1", "modelId": modelID, "playerId": p.ID, "timeClass": "rapid",
			"engine": map[string]any{"name": s.engines.Version(), "rootNodes": 60000, "candidateNodes": 180000, "threads": 1, "hashMb": 16}, "parameters": map[string]any{"penalty": 2}, "test": map[string]any{"positions": 48, "games": 24}}
		raw, _ := json.Marshal(profile)
		_, err = s.store.Pool.Exec(ctx, `UPDATE bot_models SET metrics=jsonb_set(metrics,'{calibration}',$2::jsonb) WHERE id=$1`, modelID, raw)
		if err != nil {
			t.Fatal(err)
		}
		resp, done := postJSON(t, path+"?timeClass=rapid", nil)
		if resp.StatusCode != http.StatusOK || done["queued"] != false {
			t.Fatalf("ready requeued: %d %v", resp.StatusCode, done)
		}
		r, err := http.Get(fmt.Sprintf("%s/api/players/%d/bot?timeClass=rapid", ts.URL, p.ID))
		if err != nil {
			t.Fatal(err)
		}
		var out map[string]any
		if err = json.NewDecoder(r.Body).Decode(&out); err != nil {
			t.Fatal(err)
		}
		r.Body.Close()
		if out["calibrationJob"] == nil || out["bot"].(map[string]any)["id"] != float64(modelID) {
			t.Fatalf("missing calibration state: %v", out)
		}
	}
}

func TestCalibrationNodeValidationAndCache(t *testing.T) {
	ts, _ := newTestServer(t, nil)
	for _, nodes := range []int{-1, 300001} {
		resp, _ := postJSON(t, ts.URL+"/api/analyse", map[string]any{"fen": startingFEN, "nodes": nodes})
		if resp.StatusCode != 400 {
			t.Fatalf("nodes %d: %d", nodes, resp.StatusCode)
		}
	}
	for _, nodes := range []int{12000, 18000} {
		body := map[string]any{"fen": startingFEN, "nodes": nodes, "multiPv": 3, "moveTimeMs": 3000}
		resp, first := postJSON(t, ts.URL+"/api/analyse", body)
		if resp.StatusCode != 200 || first["engineVersion"] == nil || first["cached"] == true {
			t.Fatalf("fresh nodes: %d %v", resp.StatusCode, first)
		}
		_, second := postJSON(t, ts.URL+"/api/analyse", body)
		if second["cached"] != true {
			t.Fatalf("node cache miss: %v", second)
		}
	}
}

func TestSavedCalibrationRejectsStaleScopeAndSettings(t *testing.T) {
	raw := `{"version":1,"policyVersion":"quality-v1","status":"ready","modelSha256":"hash","modelId":1,"playerId":2,"timeClass":"rapid","engine":{"name":"Stockfish","rootNodes":60000,"candidateNodes":180000,"threads":1,"hashMb":16},"parameters":{"penalty":0},"test":{"positions":48,"games":24}}`
	bot := store.Bot{ID: 1, PlayerID: 2, TimeClass: "rapid", SHA256: "hash"}
	var baseline savedCalibration
	if err := json.Unmarshal([]byte(raw), &baseline); err != nil {
		t.Fatal(err)
	}
	if !baseline.current(bot, "Stockfish") {
		t.Fatal("valid profile rejected")
	}
	cases := []func(*savedCalibration){
		func(c *savedCalibration) { c.ModelID = 3 }, func(c *savedCalibration) { c.PlayerID = 3 },
		func(c *savedCalibration) { c.TimeClass = "blitz" }, func(c *savedCalibration) { c.Engine.RootNodes = 100 },
		func(c *savedCalibration) { c.Engine.CandidateNodes = 100 }, func(c *savedCalibration) { c.Engine.HashMB = 32 },
		func(c *savedCalibration) { c.Parameters = nil }, func(c *savedCalibration) { c.Parameters.Penalty = nil },
		func(c *savedCalibration) { c.Test = nil }, func(c *savedCalibration) { c.Test.Positions = 2 },
	}
	for i, change := range cases {
		var profile savedCalibration
		if err := json.Unmarshal([]byte(raw), &profile); err != nil {
			t.Fatal(err)
		}
		change(&profile)
		if profile.current(bot, "Stockfish") {
			t.Fatalf("incompatible case %d accepted", i)
		}
	}
}
