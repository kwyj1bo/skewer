// Types for the Skewer API (apps/api/internal/report and store).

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
  patterns: Patterns | null;
  /** The player's moves, and how many had engine scores (absent on reports before coverage existed). */
  playerMoves?: number; scoredMoves?: number;
  /** Results by opponent rating minus the player's, lowest band first (absent on older reports). */
  byRatingGap?: { label: string; record: WDL }[];
  /** Opening tree of the report's games (absent on older reports). */
  tree?: { white: TreeNode; black: TreeNode };
  /** Deep re-check of the mistakes and training puzzles; null until the job finishes. */
  deep?: Deep | null;
};

/** A position in the opening tree; counts are games from the scouted player's view. */
export type TreeNode = {
  san?: string; uci?: string; n: number; w: number; d: number; l: number; last?: string; first?: string; c?: TreeNode[]; g?: number[];
  /** Sum of rating-expected scores over the r games with both ratings known. */
  e?: number; r?: number;
  /** The player's real points over the same r rated games. */
  rp?: number;
};

export type PuzzleMove = {
  uci: string; san: string; cp: number; mate?: number; chances: number; lineSan: string[]; lineUci: string[];
  capture: boolean; check: boolean;
};

export type Puzzle = {
  id: string; gameId: number; ply: number; gameUrl: string; opening: string; phase: string;
  fenBefore: string; fen: string; solverColor: "white" | "black"; theirMove: string; theirUci: string;
  moveNumber: string; judgement: "mistake" | "blunder"; winDrop: number;
  solutions: PuzzleMove[]; others: PuzzleMove[]; unique: boolean; difficulty: "easy" | "medium" | "hard";
};

export type Deep = {
  depth: number; engine: string; checked: number; confirmed: number;
  refuted: { gameId: number; ply: number; winDrop: number }[]; puzzles: Puzzle[]; seconds: number; at: string;
  /** Deep judgement of every checked mistake (absent on results from before it existed). */
  checks?: DeepCheck[]; failed?: number;
};

/** One reported mistake judged again deeper; scores are centipawns from the scouted player's side. */
export type DeepCheck = {
  gameId: number; ply: number; confirmed: boolean; judgement: "" | "inaccuracy" | "mistake" | "blunder";
  winDrop: number; evalBefore: number; evalAfter: number; best?: string; bestUci?: string;
};

export type ScoutGame = {
  id: number; url: string; playedAt: string; color: "white" | "black"; opponent: string; opponentRating: number;
  rating: number; result: "win" | "draw" | "loss"; termination: string; opening: string; eco: string;
  timeControl: string; plies: number;
};

export type ScoutStatus = "queued" | "fetching" | "analysing" | "done" | "failed";

export type Scout = {
  id: string; playerId: number; timeClass: TimeClass; maxGames: number; status: ScoutStatus;
  progress: number; message: string; error?: string; report?: Report; createdAt: string;
  /** For finished scouts: state of the background jobs that add to the report, by job kind. */
  enrichment?: Partial<Record<"scout.deep" | "ml.patterns", "queued" | "running" | "done" | "dead">>;
  deepEnabled?: boolean;
};

/** Where the deep check of a finished report stands. */
export type DeepState = "done" | "working" | "failed" | "off";
export function deepState(s: Scout): DeepState {
  if (s.report?.deep) return "done";
  if (s.deepEnabled === false) return "off";
  const job = s.enrichment?.["scout.deep"];
  if (job === "dead") return "failed";
  if (job === "done") return "failed"; // finished without writing a result
  // deep is null but no job exists (never queued, or reaped): nothing will
  // arrive unless it is queued again. Reports from before the deep check
  // (deep undefined) have it queued automatically by useScout.
  if (!job && s.report?.deep === null) return "failed";
  return "working";
}

export type BookMove = { uci: string; san: string; count: number; score: number; lastPlayed: string };

export type EngineLine = { move: string; san: string; cp: number; mate?: number; pv: string[]; pvSan: string[] | null; depth: number };

export type QualityCalibration = {
  version: number; policyVersion: string; modelSha256: string;
  modelId?: number; playerId?: number; timeClass?: string;
  status: "queued" | "running" | "ready" | "limited" | "insufficient";
  engine?: { name: string; rootNodes: number; candidateNodes: number; threads: number; hashMb: number };
  parameters?: { penalty: number };
  phases?: Partial<Record<"opening" | "middlegame" | "endgame", { penalty: number }>>;
  validation?: { positions: number; games: number; humanMeanLossCp: number; botMeanLossCp: number };
  test?: { positions: number; games: number; humanMeanLossCp: number; botMeanLossCp: number; gapCp: number; meanLossCi95: [number, number]; moveMatch: number };
  reason?: string; completedAt?: string;
  progress?: { completed: number; total: number; partition?: string };
};

export type BotMetrics = {
  modelFamily?: "resnet" | "maia3";
  conditioning?: { selfElo: number; opponentElo: number; history: number; timeInfo: boolean };
  split?: string;
  train_games?: number; val_games?: number;
  historical?: { genericFallback: boolean; alpha: number | null };
  selectedValidation?: { top1: number; top3: number; nll: number };
  neuralAcceptance?: { baseCalibratedNll: number; candidateCalibratedNll?: number };
  base_model: string; personal: boolean; games: number; train_positions: number; val_positions: number;
  base: { top1: number; top3: number; nll: number }; tuned: { top1: number; top3: number; nll: number };
  temperature: number;
  calibration?: QualityCalibration;
  timeClass?: string;
  historyScope?: "full_public" | "recent";
  coverage?: { complete: boolean; fetchedGames: number; newGames: number };
  available_positions?: number; available_games?: number; loaded_positions?: number;
  dataset_limited?: boolean; test_positions?: number; test_games?: number;
  test?: { deployed?: { top1: number; top3: number; nll: number }; base: { top1: number; top3: number; nll: number }; selected: { top1: number; top3: number; nll: number } } | null;
};

export type BotInfo = {
  available?: boolean;
  modelFamily?: "resnet" | "maia3";
  baseModel: string;
  engineVersion?: string;
  modelUrl?: string;
  historyUrl?: string;
  coverage?: { timeClass: string; fullHistory: boolean; complete: boolean; fetchedGames: number; newGames: number };
  bot?: { id: number; playerId?: number; timeClass?: string; sha256?: string; baseModel: string; personal: boolean; games: number; positions: number; temperature: number; metrics: BotMetrics; createdAt: string };
  calibrationJob?: { kind: "ml.calibrate"; status: "queued" | "running" | "done" | "dead"; error?: string; updatedAt: string };
  job?: { fullHistory?: boolean; kind?: "bot.fetch" | "ml.bot"; status: "queued" | "running" | "done" | "dead"; error?: string; updatedAt: string;
    progress?: { stage: string; epoch?: number; epochs?: number; completed: number; total: number } };
  /** Share of the player's moves that were mistakes or blunders, per game phase (from their latest scout). */
  errorRates?: Partial<Record<"opening" | "middlegame" | "endgame", number>>;
  /** Estimated seconds until the bot is ready, while a bot job is queued or running. */
  etaSeconds?: number;
};

// lift = share among this player's mistakes / share among other scouted players' mistakes (absent until there is enough data).
export type ThemeCount = { theme: string; label: string; count: number; share: number; lift?: number; examples: { gameId: number; ply: number }[] };
export type Patterns = {
  mistakes: number; missed: ThemeCount[]; allowed: ThemeCount[]; headline: string[]; calibrated?: boolean; silhouette?: number | null; model: string;
  clusters: { size: number; themes: string[]; phase: string; examples: { gameId: number; ply: number }[] }[];
};
export type SimilarMistake = {
  gameId: number; ply: number; fen: string; played: string; playedUci: string; best?: string; bestUci?: string;
  judgement: string; gameUrl: string; similarity: number; missed: Record<string, number> | null;
};

export type WatchChange = { kind: string; text: string };
export type WatchItem = {
  playerId: number; platform: Platform; username: string; timeClass: string; since: string;
  latestScoutId: string | null; unread: number; lastChanges: WatchChange[] | null; lastChangedAt: string | null;
};
