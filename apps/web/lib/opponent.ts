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

/** A personal model is only claimed when the API also supplies its file. */
export function botReadiness(info: BotInfo | null) {
  if (!info)
    return { title: "Checking the opponent model", detail: "Their historical moves are available after scouting." };
  const busy = info.job?.status === "queued" || info.job?.status === "running";
  if (info.bot?.personal && info.modelUrl) {
    return {
      title: "Personal model ready",
      detail: `Learned from ${info.bot.games} games. It approximates their choices; it cannot reproduce every move.`,
    };
  }
  if (busy)
    return {
      title: "Personal model training",
      detail:
        "Rehearse their historical openings now. A general human model fills in outside their games until training finishes.",
    };
  if (info.job?.status === "dead")
    return {
      title: "Training needs another attempt",
      detail: "Historical moves still work. Outside those positions, a general human model plays.",
    };
  return {
    title: "Historical repertoire ready",
    detail:
      "A general human model fills in outside their games. Train a personal model to learn more of their choices.",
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
