package store_test

import (
	"context"
	"errors"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
	"github.com/kwyj1bo/skewer/apps/api/internal/store"
	"github.com/kwyj1bo/skewer/apps/api/internal/testutil"
)

func TestPhaseErrorRatesRequiresExactScope(t *testing.T) {
	pool := testutil.DB(t)
	ctx := context.Background()
	s := store.New(pool)
	player, err := store.UpsertPlayer(ctx, pool, sources.PlatformLichess, "target")
	if err != nil {
		t.Fatal(err)
	}
	add := func(tc, report string) {
		t.Helper()
		_, err := pool.Exec(ctx, `INSERT INTO scouts(player_id,time_class,max_games,status,report,finished_at)
    VALUES($1,$2,50,'done',$3,now())`, player.ID, tc, report)
		if err != nil {
			t.Fatal(err)
		}
	}
	add("blitz", `{"phases":[{"phase":"opening","moves":100,"errorsPer100":20}]}`)
	for _, tc := range []string{"rapid", "all", ""} {
		if rates, err := s.PhaseErrorRates(ctx, player.ID, tc); !errors.Is(err, store.ErrNotFound) || rates != nil {
			t.Errorf("scope %q inherited blitz rates: %v %v", tc, rates, err)
		}
	}
	add("all", `{"phases":[{"phase":"opening","moves":100,"errorsPer100":30}]}`)
	for _, tc := range []string{"all", ""} {
		rates, err := s.PhaseErrorRates(ctx, player.ID, tc)
		if err != nil || rates["opening"] != 0.3 {
			t.Errorf("scope %q: %v %v", tc, rates, err)
		}
	}
	add("rapid", `{"phases":[{"phase":"opening","moves":100,"errorsPer100":10}]}`)
	rates, err := s.PhaseErrorRates(ctx, player.ID, "rapid")
	if err != nil || rates["opening"] != 0.1 {
		t.Fatalf("rapid rates: %v %v", rates, err)
	}
}
