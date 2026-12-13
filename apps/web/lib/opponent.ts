import { Chess } from "chess.js";
import { fullFen, playUci } from "./chess";
import type { BotInfo, Report } from "./types";

export const START_POSITION = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
export type PlayingColor = "white" | "black";

export function opponentColor(yours: PlayingColor): PlayingColor {
  return yours === "white" ? "black" : "white";
}

export function playLink(scoutId: string, yours: PlayingColor = "white"): string {
  return `/play?${new URLSearchParams({ scout: scoutId, color: yours })}`;
}

/** Admission and status use the same evidence of completed personal training. */
export function personalModelReady(info: BotInfo | null): boolean {
  const model = info?.bot;
  return Boolean(model?.personal && info?.modelUrl && model.metrics?.historyScope === "full_public"
    && model.metrics.coverage?.complete && !model.metrics.dataset_limited);
}

export function botReadiness(info: BotInfo | null) {
  if (!info)
    return { title: "Checking the opponent model", detail: "Checking training scope and model availability." };
  const busy = info.job?.status === "queued" || info.job?.status === "running";
  if (personalModelReady(info)) {
    return {
      title: busy ? "Personal model ready · refreshing" : "Personal model ready",
      detail: `Learned from ${info.bot!.games} games after a full public import. It approximates their choices; it cannot reproduce every move.`,
    };
  }
  if (busy)
    return {
      title: "Personal model training",
      detail: "Full-history training is not ready. The work continues in the background; return here when it finishes.",
    };
  if (info.job?.status === "dead")
    return {
      title: "Training needs another attempt",
      detail: "Review the training error and retry. You can explicitly choose a general model for practice.",
    };
  if (info.bot?.personal && info.modelUrl)
    return { title: "Partial personal model", detail: "This model lacks verified full-history training. Retrain or explicitly choose the partial model." };
  return {
    title: "Historical repertoire ready",
    detail: info.bot ? "Personal training did not improve move prediction. A general model is available for optional practice."
      : "Train a personal model on their public history before starting a personal-model session.",
  };
}

/** Legal positions after their mistakes, with the user's colour to move. */
export function rehearsalPositions(report: Report, yours: PlayingColor) {
  const refuted = new Set((report.deep?.refuted ?? []).map((m) => `${m.gameId}-${m.ply}`));
  return report.mistakes
    .filter((m) => m.playerColor !== yours && !refuted.has(`${m.gameId}-${m.ply}`))
    .flatMap((m) => {
      try {
        const fen = fullFen(m.fen).split(" ");
        fen[5] = String(Math.floor((m.ply - 1) / 2) + 1);
        const game = new Chess(fen.join(" "));
        if (!playUci(game, m.playedUci) || game.isGameOver()) return [];
        if ((game.turn() === "w" ? "white" : "black") !== yours) return [];
        return [
          {
            id: `${m.gameId}-${m.ply}`,
            fen: game.fen(),
            label: `${m.moveNumber}${m.played} · ${m.opening}`,
            gameUrl: m.gameUrl,
          },
        ];
      } catch {
        return [];
      }
    })
    .slice(0, 8);
}
