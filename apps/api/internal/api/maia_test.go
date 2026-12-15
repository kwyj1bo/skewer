package api

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/config"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
)

func TestMaiaFamilyIsScopedAndPropagated(t *testing.T) {
	ts, s := newTestServer(t, func(c *config.Config) { c.Maia3Enabled = true })
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, s.store.Pool, "lichess", "maia-player")
	if err != nil {
		t.Fatal(err)
	}
	for _, family := range []string{"resnet", "maia3"} {
		url := fmt.Sprintf("%s/api/players/%d/bot?modelFamily=%s&timeClass=blitz&fullHistory=true", ts.URL, player.ID, family)
		response, body := postJSON(t, url, map[string]any{})
		if response.StatusCode != http.StatusAccepted || body["queued"] != true {
			t.Fatalf("%s: %v", family, body)
		}
	}
	var n int
	err = s.store.Pool.QueryRow(ctx, `SELECT count(DISTINCT payload->>'modelFamily') FROM jobs WHERE kind='bot.fetch'`).Scan(&n)
	if err != nil || n != 2 {
		t.Fatalf("model families lost: %d %v", n, err)
	}
	for _, name := range []string{"base-1500", "maia3-5m"} {
		_, err = s.store.Pool.Exec(ctx, `INSERT INTO bot_models(player_id,time_class,base_model,personal,games,positions,temperature,onnx,sha256,metrics)
		VALUES($1,'blitz',$2,true,100,3000,1,'test','test','{}')`, player.ID, name)
		if err != nil {
			t.Fatal(err)
		}
	}
	for _, family := range []string{"resnet", "maia3"} {
		response, err := http.Get(fmt.Sprintf("%s/api/players/%d/bot?modelFamily=%s&timeClass=blitz", ts.URL, player.ID, family))
		if err != nil {
			t.Fatal(err)
		}
		var body struct {
			Bot         store.Bot `json:"bot"`
			ModelFamily string    `json:"modelFamily"`
		}
		err = json.NewDecoder(response.Body).Decode(&body)
		response.Body.Close()
		if err != nil || body.ModelFamily != family || (body.Bot.BaseModel == "maia3-5m") != (family == "maia3") {
			t.Fatalf("cross-family response: %+v %v", body, err)
		}
	}
	response, _ := postJSON(t, fmt.Sprintf("%s/api/players/%d/bot?modelFamily=unknown", ts.URL, player.ID), map[string]any{})
	if response.StatusCode != http.StatusBadRequest {
		t.Fatal("unknown family accepted")
	}
}

func TestMaiaServingRequiresOperatorConfiguration(t *testing.T) {
	ts, s := newTestServer(t, nil)
	ctx := context.Background()
	player, err := store.UpsertPlayer(ctx, s.store.Pool, "lichess", "disabled-maia")
	if err != nil {
		t.Fatal(err)
	}
	response, _ := postJSON(t, fmt.Sprintf("%s/api/players/%d/bot?modelFamily=maia3", ts.URL, player.ID), map[string]any{})
	if response.StatusCode != http.StatusServiceUnavailable {
		t.Fatal("Maia training enabled by default")
	}
	var id int64
	err = s.store.Pool.QueryRow(ctx, `INSERT INTO bot_models(player_id,time_class,base_model,personal,games,positions,temperature,onnx,sha256,metrics)
	VALUES($1,'blitz','maia3-5m',true,100,3000,1,'test','test','{}') RETURNING id`, player.ID).Scan(&id)
	if err != nil {
		t.Fatal(err)
	}
	download, err := http.Get(fmt.Sprintf("%s/api/bots/%d.onnx", ts.URL, id))
	if err != nil {
		t.Fatal(err)
	}
	download.Body.Close()
	if download.StatusCode != http.StatusServiceUnavailable {
		t.Fatal("Maia weights served without operator configuration")
	}
}
