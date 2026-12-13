package store

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/kwyj1bo/skewer/apps/api/internal/sources"
)

func existingCompleteGame(ctx context.Context, tx pgx.Tx, g sources.Game, sans string, plies int) (int64, bool, error) {
	var id int64
	var storedSAN, result string
	var storedPlies, moves int
	err := tx.QueryRow(ctx, `SELECT g.id,g.moves_san,g.plies,g.result,
        (SELECT count(*) FROM game_moves WHERE game_id=g.id)
        FROM games g WHERE platform=$1 AND external_id=$2`, g.Platform, g.ExternalID).
		Scan(&id, &storedSAN, &storedPlies, &result, &moves)
	if err != nil {
		return 0, false, err
	}
	if storedSAN != sans || storedPlies != plies || moves != plies || result != g.Result {
		return 0, false, fmt.Errorf("stored game %s/%s is incomplete or differs from provider", g.Platform, g.ExternalID)
	}
	return id, false, nil
}
