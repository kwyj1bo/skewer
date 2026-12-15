import type { Chess } from "chess.js";
import { predict, sample, type Prediction, type RatingConditioning } from "./model";

type Options = {
  temperature: number;
  ratings?: RatingConditioning;
  rand?: () => number;
  predict?: (url: string, game: Chess, ratings?: RatingConditioning) => Promise<Prediction>;
};

/** Human simulation samples only the learned legal policy. No book or engine override. */
export async function humanReply(url: string, game: Chess, options: Options) {
  if (game.isGameOver()) throw new Error("The game has ended.");
  const prediction = await (options.predict ?? predict)(url, game, options.ratings);
  const choice = sample(prediction.moves, options.temperature, prediction.moves.length, options.rand);
  const legal = game.moves({ verbose: true }).find((move) => move.lan === choice.move.lan);
  if (!legal) throw new Error("The model returned an illegal reply.");
  return { move: legal, probability: choice.p };
}
