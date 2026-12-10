// Types for the Skewer API (backend/internal/report and store).

export type Platform = "lichess" | "chesscom" | "upload";
export type TimeClass = "all" | "bullet" | "blitz" | "rapid" | "classical" | "correspondence";

export type Player = { id: number; platform: Platform; username: string; ratings: Record<string, number> | null };

export type WDL = {
  games: number; wins: number; draws: number; losses: number;
  score: number; scoreLow: number; scoreHigh: number;
};

export type OpeningLine = {
  family: string; name: string; eco: string; record: WDL; accuracy?: number; sampleGames: string[] | null;
};

export type MoveShare = { move: string; games: number; share: number; score: number };

export type PhaseStats = {
  phase: "opening" | "middlegame" | "endgame"; moves: number; accuracy?: number;
  inaccuracies: number; mistakes: number; blunders: number; blundersPer100: number; errorsPer100: number;
};

export type Mistake = {
  gameId: number; gameUrl: string; ply: number; moveNumber: string; hash: string; fen: string;
  played: string; playedUci: string; best?: string; bestUci?: string; judgement: "mistake" | "blunder";
  winDrop: number; evalBefore: number; evalAfter: number; phase: string; clockSecs?: number;
  opening: string; playerColor: "white" | "black"; opponentRating: number;
};

export type Priority = {
  youPlay: "white" | "black"; line: string; games: number; share: number;
  oppScore: number; oppScoreLow: number; oppScoreHigh: number;
  confidence: "high" | "medium" | "low"; value: number; reason: string;
};

export type Report = {
  version: number; generatedAt: string; player: Player; timeClass: TimeClass;
  gamesAnalysed: number; gamesWithEval: number; from?: string; to?: string;
  overall: WDL; asWhite: WDL; asBlack: WDL; avgOpponentRating: number; accuracy?: number;
  openingsAsWhite: OpeningLine[]; openingsAsBlack: OpeningLine[];
  repertoire: { firstMoveAsWhite: MoveShare[]; repliesAsBlack: { [white: string]: MoveShare[] } };
  phases: PhaseStats[];
  clock: {
    movesWithClock: number; movesUnderPressure: number; errorRateUnderPressure: number;
    errorRateNormal: number; gamesInTimeTrouble: number; lossesOnTime: number;
  };
  conversion: { winningGames: number; converted: number; rate?: number; losingGames: number; saved: number; saveRate?: number };
  endings: { [kind: string]: number };
  mistakes: Mistake[]; priorities: Priority[]; avoid: Priority[]; insights: string[];
  patterns: unknown[];
};

export type ScoutStatus = "queued" | "fetching" | "analysing" | "done" | "failed";

export type Scout = {
  id: string; playerId: number; timeClass: TimeClass; maxGames: number; status: ScoutStatus;
  progress: number; message: string; error?: string; report?: Report; createdAt: string;
};

export type BookMove = { uci: string; san: string; count: number; score: number; lastPlayed: string };

export type EngineLine = { move: string; san: string; cp: number; mate?: number; pv: string[]; pvSan: string[] | null; depth: number };
