package api

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/config"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

func TestHistoricalPolicyArtifactServing(t *testing.T) {
	ts, s := newTestServer(t, nil)
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, s.store.Pool, "lichess", "history-player")
	if err != nil {
		t.Fatal(err)
	}
	artifact := `{"version":1,"alpha":4,"history":{"version":1,"gameIds":[1],"counts":{},"metadata":{}}}`
	for _, base := range []string{"base-1500", "maia3-5m", "maia3-23m", "maia3-79m"} {
		var id int64
		err = s.store.Pool.QueryRow(ctx, `INSERT INTO bot_models(player_id,time_class,base_model,personal,games,positions,temperature,onnx,sha256,metrics,historical_policy)
		VALUES($1,'blitz',$2,true,100,3000,1,'test','test','{}',$3) RETURNING id`, player.ID, base, artifact).Scan(&id)
		if err != nil {
			t.Fatal(err)
		}
		url := fmt.Sprintf("%s/api/bots/%d/history", ts.URL, id)
		response, err := http.Get(url)
		if err != nil {
			t.Fatal(err)
		}
		body, _ := io.ReadAll(response.Body)
		response.Body.Close()
		if strings.HasPrefix(base, "maia3-") {
			if response.StatusCode != http.StatusServiceUnavailable {
				t.Fatalf("ungated %s: %d", base, response.StatusCode)
			}
			continue
		}
		if response.StatusCode != http.StatusOK || !json.Valid(body) || !strings.Contains(string(body), `"alpha": 4`) {
			t.Fatalf("history: %d %s", response.StatusCode, body)
		}
		if !strings.Contains(response.Header.Get("Cache-Control"), "immutable") {
			t.Fatal("history is not immutable")
		}
		request, _ := http.NewRequest(http.MethodGet, url, nil)
		request.Header.Set("If-None-Match", response.Header.Get("ETag"))
		cached, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		cached.Body.Close()
		if cached.StatusCode != http.StatusNotModified {
			t.Fatal("history ETag ignored")
		}
		_, err = s.store.Pool.Exec(ctx, `UPDATE bot_models SET historical_policy=NULL WHERE id=$1`, id)
		if err != nil {
			t.Fatal(err)
		}
		missing, err := http.Get(url)
		if err != nil {
			t.Fatal(err)
		}
		body, _ = io.ReadAll(missing.Body)
		missing.Body.Close()
		if string(body) != "null" {
			t.Fatalf("legacy model history: %s", body)
		}
	}
	for _, path := range []string{"nope", "0", "99999999"} {
		response, err := http.Get(ts.URL + "/api/bots/" + path + "/history")
		if err != nil {
			t.Fatal(err)
		}
		response.Body.Close()
		if response.StatusCode != http.StatusBadRequest && response.StatusCode != http.StatusNotFound {
			t.Fatalf("bad model accepted: %d", response.StatusCode)
		}
	}
}

func TestHistoricalPolicyURLTracksStoredArtifact(t *testing.T) {
	ts, s := newTestServer(t, func(c *config.Config) { c.Maia3Enabled = true })
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, s.store.Pool, "lichess", "enabled-history")
	if err != nil {
		t.Fatal(err)
	}
	var id int64
	err = s.store.Pool.QueryRow(ctx, `INSERT INTO bot_models(player_id,time_class,base_model,personal,games,positions,temperature,onnx,sha256,metrics,historical_policy)
	VALUES($1,'blitz','maia3-79m',true,100,3000,1,'test','test','{}','{"version":1,"alpha":null,"history":{"version":1,"gameIds":[],"counts":{},"metadata":{}}}') RETURNING id`, player.ID).Scan(&id)
	if err != nil {
		t.Fatal(err)
	}
	for _, stored := range []bool{true, false} {
		if !stored {
			if _, err := s.store.Pool.Exec(ctx, `UPDATE bot_models SET historical_policy=NULL WHERE id=$1`, id); err != nil {
				t.Fatal(err)
			}
		}
		response, err := http.Get(fmt.Sprintf("%s/api/players/%d/bot?modelFamily=maia3&timeClass=blitz", ts.URL, player.ID))
		if err != nil {
			t.Fatal(err)
		}
		var body map[string]any
		err = json.NewDecoder(response.Body).Decode(&body)
		response.Body.Close()
		if err != nil {
			t.Fatal(err)
		}
		url, exists := body["historyUrl"]
		if exists != stored {
			t.Fatalf("history URL mismatch: stored=%v %v", stored, body)
		}
		if !stored {
			continue
		}
		download, err := http.Get(ts.URL + url.(string))
		if err != nil {
			t.Fatal(err)
		}
		download.Body.Close()
		if download.StatusCode != http.StatusOK {
			t.Fatalf("configured Maia history unavailable: %d", download.StatusCode)
		}
	}
}
