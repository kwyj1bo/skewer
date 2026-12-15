# Maia-3 integration progress

## Audit

- Starting revision: `9a0898178fc682a4c552fc180d4dab6306b55c92`.
- The API and import worker use Go. Training uses Python. The browser runs ONNX.
- Existing models use 17 board planes and 4,096 moves. Underpromotions are excluded.
- Existing opponent splits use game hashes. They are not chronological.
- Default practice uses Stockfish quality penalties. Raw practice still overrides the model with an opening book.
- Some historical results describe older sampling and practice policies. They are not evidence for Maia-3.
- Existing public games are available in the local database. Experiments can use a read-only snapshot without another archive download.

## Upstream research

- Code revision: `1e13597c42d4858b7cfd7cfdae01e297263364b2`.
- Weight revision: `b6559de2398d7140b985f28fd2c19fb5e47ddabe`, `UofTCSSLab/Maia3-5M`.
- The 5M preset uses eight historical boards, 64 square tokens, eight transformer blocks, and geometric attention bias.
- The move vocabulary contains 4,352 entries, including all four promotion types.
- Each historical board uses its own side-to-move perspective. Short histories repeat the earliest available board.
- Ratings enter as integer Elo values. Upstream interpolates rating embeddings internally.
- The released 5M preset does not use clock or time-control inputs. Time control must select the training dataset.
- Upstream provides inference, not an opponent fine-tuning API.
- The supplied 2020 paper concerns earlier Maia personalization. The Maia-3 paper is [Chessformer](https://arxiv.org/abs/2605.19091).
- Source code has an AGPL-3.0 license. The weight repository has no separate license file or license metadata. Its card refers to the code repository. Weight redistribution needs clarification. Do not commit downloaded or derived weights.

## Execution

Repository inspection and upstream research are complete for the affected paths. Baseline evaluation, inference parity, personalization, browser integration, and checks are in progress.

No Maia-3 improvement has been measured yet. No large dataset download or paid training job has started.
