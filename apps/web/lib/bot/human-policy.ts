import type { Chess } from "chess.js";
import { predict, sample, type Prediction, type RatingConditioning } from "./model";
import { loadHistoricalPolicy, mixHistoricalPolicy } from "./historical-policy";

type Options = {
  historyUrl?: string;
  temperature: number;
  ratings?: RatingConditioning;
  rand?: () => number;
  predict?: (url: string, game: Chess, ratings?: RatingConditioning) => Promise<Prediction>;
};

/** Human simulation samples only the learned legal policy. No book or engine override. */
export async function humanReply(url: string, game: Chess, options: Options) {
  if (game.isGameOver()) throw new Error("The game has ended.");
  const prediction = await humanPrediction(url, game, options);
  const moves = prediction.moves;
  const choice = sample(moves, options.historyUrl ? 1 : options.temperature, moves.length, options.rand);
  const legal = game.moves({ verbose: true }).find((move) => move.lan === choice.move.lan);
  if (!legal) throw new Error("The model returned an illegal reply.");
  return { move: legal, probability: choice.p };
}

/** Match the displayed probabilities to the policy used for a human reply. */
export async function humanPrediction(url: string, game: Chess, options: Options): Promise<Prediction> {
  const prediction = await (options.predict ?? predict)(url, game, options.ratings);
  if (!options.historyUrl) return prediction;
  const history = await loadHistoricalPolicy(options.historyUrl);
  return { ...prediction, moves: mixHistoricalPolicy(game, prediction.moves, options.temperature, history) };
}
