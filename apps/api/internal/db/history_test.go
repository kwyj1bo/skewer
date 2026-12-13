package db_test

import (
	"context"
	"os"
	"testing"

	"github.com/kwyj1bo/skewer/apps/api/internal/testutil"
)

func TestHistoryMigrationPreservesLegacyModel(t *testing.T) {
	pool := testutil.DB(t)
	ctx := context.Background()
	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	_, err = tx.Exec(ctx, `CREATE SCHEMA history_migration_test;
 SET LOCAL search_path=history_migration_test,public;
 CREATE TABLE players(id BIGINT PRIMARY KEY);
 INSERT INTO players VALUES(1);
 CREATE TABLE bot_models(id BIGINT PRIMARY KEY, player_id BIGINT,created_at TIMESTAMPTZ DEFAULT now(),onnx BYTEA);
 INSERT INTO bot_models(id,player_id,onnx) VALUES(1,1,'\x010203');`)
	if err != nil {
		t.Fatal(err)
	}
	migration, err := os.ReadFile("migrations/0011_bot_history.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, string(migration)); err != nil {
		t.Fatal(err)
	}
	var blob []byte
	var tc *string
	if err := tx.QueryRow(ctx, `SELECT onnx,time_class FROM bot_models WHERE id=1`).Scan(&blob, &tc); err != nil {
		t.Fatal(err)
	}
	if tc != nil || len(blob) != 3 {
		t.Fatalf("legacy model changed: %v %v", blob, tc)
	}
	var complete bool
	if err := tx.QueryRow(ctx, `INSERT INTO bot_fetch_runs(job_id,player_id,time_class,full_history) VALUES(1,1,'rapid',true) RETURNING complete`).Scan(&complete); err != nil {
		t.Fatal(err)
	}
	if complete {
		t.Fatal("new import starts complete")
	}
}
