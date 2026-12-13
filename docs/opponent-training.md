# Opponent training and the practice coach

Skewer supports preparation before an offline match. A personal model predicts an opponent's historical move choices. It cannot reproduce a person exactly.

## From username to practice

1. Select Chess.com or Lichess, enter a username, and select a time control.
2. Skewer builds a quick report from the requested recent games.
3. A background job imports the full public archive of finished standard games for that time control.
4. The ML worker fine-tunes a pretrained chess network on eligible moves by that player.
5. The practice screen enables personal play after full import and accepted personal training finish.

Import counts appear beside the board. A recent report and a full training archive have different coverage. The interface shows both.

The user can explicitly select a general or partial model while waiting. Personal mode does not silently substitute Stockfish when its model fails. Historical book replies still come from the report's game manifest.

## Why use a neural network?

The existing PyTorch network learns which move a human chooses from a legal position. Its board encoder supplies piece locations, castling rights, and the en passant square. A policy head predicts moves. A value head predicts results.

Personal training starts with a rating-band network, freezes its early layers, and adjusts later layers using the opponent's own moves. It does not train a chess engine from scratch for each username.

Full-history training has no position-count cap. A server cursor streams database rows into compact arrays. Training and evaluation process batches. Dataset memory still grows with position count. Large accounts need more memory and time.

Only eligible moves enter the dataset. The current encoder excludes underpromotions. Moves with a known clock below 20 seconds are excluded. Unsupported variants and custom starting positions are excluded during ingestion. Public archives cannot supply deleted or private games.

## Measure imitation without leaking games

The split assigns whole games to training, validation, and an independent test partition. About five-sevenths train the model. One-seventh selects the model and temperature. One-seventh reports independent test results.

All eligible games enter this process. Held-out moves are intentionally excluded from fitting. Training on test games would make the displayed accuracy misleading.

Skewer keeps the personal model only when validation likelihood improves over the base model. Metrics include:

- Imported games and completed archive coverage.
- Available and loaded positions, training scope, and any dataset limit.
- Training, validation, and test game counts.
- Base and selected model move-match rates and negative log likelihood.
- Independent metrics for the exported ONNX model, export validation, and training duration.

Top-one move match means the model ranked the historical move first. It does not measure Elo, playing strength, or the probability of predicting the next real encounter.

## Import and model isolation

Models and jobs are scoped by player and time control. Legacy models with unknown scope remain stored but are not served as scoped models.

Chess.com imports checkpoint completed monthly archives. Lichess imports checkpoint stream timestamps. The job yields between bounded slices and resumes from its persisted cursor. Repeated games are deduplicated. Database failures stop the job instead of claiming a complete archive.

The API exposes import coverage from `GET /api/players/{id}/bot?timeClass=rapid`. Request a full import and training with:

```http
POST /api/players/{id}/bot?timeClass=rapid&fullHistory=true
```

Provider evaluations can support scouting. Neural imitation learns real moves and does not require Stockfish to evaluate every historical position first. Deep engine analysis remains a separate task.

## AI explanations

Open the practice coach beside the board and select **Connect AI**. Add an Anthropic API key and select a supported model or the configured server default.

The browser keeps the key in React memory for that tab. Reloading clears it. It does not save the key to local storage, session storage, conversation history, or application logs. Each question sends it to Skewer in the `x-assistant-api-key` header. Skewer creates a separate provider client for that request and closes it afterwards.

Use HTTPS when hosting the application. The provider can charge for requests. The server receives the key to call the provider. This is not an encrypted credential vault.

For a question about the last move, the browser sends the previous position, the played move, and the resulting position. The server verifies that the move connects those positions. The assistant compares Stockfish evaluations before and after and reads exact board facts. It also has tools for legal continuations, repertoire evidence, and report statistics.

The assistant uses the stable [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create). It does not need a separately fine-tuned language model to explain moves. The chess network predicts moves. Stockfish calculates lines. The language model explains the evidence.

Without a configured server key or a user key, the local service uses deterministic demo responses. The interface labels this mode. A live provider response requires a valid key and provider access.

## Live verification on December 13, 2026

The local run used an Apple M5 with 24 GiB RAM and four PyTorch CPU threads. It imported M4rpheus's complete available Chess.com blitz archive into a separate verification database.

| Measurement | Observed result |
|---|---:|
| Imported public games | 2,658 |
| Games with eligible encoded moves | 2,654 |
| Eligible encoded moves | 70,807 |
| Training / validation / test games | 1,903 / 372 / 379 |
| Training / validation / test positions | 50,744 / 9,937 / 10,126 |
| Import job duration | 28.0 seconds |
| ML job duration | 139.0 seconds |
| Base FP32 independent top-one match | 44.46% |
| Fine-tuned FP32 independent top-one match | 47.04% |
| Exported INT8 independent top-one match | 46.83% |
| Exported INT8 independent top-three match | 71.29% |
| Exported model size | 737,919 bytes |

The exported model test evaluated all 10,126 independent positions with legal-move masking. Quantization changed predictions, so the interface distinguishes exported and pre-export measurements.

A browser smoke test loaded that ONNX model and received a legal learned reply after 1.a3. The demo coach compared the last move through the real Stockfish API. A live Anthropic answer was not tested because no user key was available.
