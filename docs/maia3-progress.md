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

1. Audited the affected frontend, API, source clients, workers, model pipeline, export, tests, and deployment configuration.
2. Reproduced a ResNet baseline from stored public games. Committed actual reports before replacing the practice path.
3. Validated the official 5M checkpoint against upstream. Added checks for both colors, real history, castling, en passant, and promotions.
4. Added chronological personalization, three adaptation strategies, validation stopping, temperature fitting, independent tests, and immutable registration.
5. Made pure human simulation the default. Removed Stockfish and opening-book overrides from that path. Kept guided ResNet practice explicit.
6. Compared four model variants. Tested head-only, final-two-block, and full tuning. Ran a fixed-holdout data sweep with 50, 100, and 250 training games.
7. Added a separate FP32 ONNX export. Verified logits and legal move parity. Added a bounded browser model cache.
8. Connected model-family selection, progress, failure states, generic/partial admission, test metrics, and actual browser inference.
9. Added regression tests and setup, architecture, measurement, and license documentation. Final checks and remote CI are recorded below.

## Findings and decisions

- On the 100-game M4rpheus sample, Maia test move match rose from 59.31% to 60.86%. EricRosen did not benefit from adaptation, so its selected weights remain generic.
- Head-only tuning reduced M4rpheus test move match. The result remains in the report.
- The DrNykterstein diagnostic sample can overlap base-model pretraining. It is not evidence of generalization beyond pretraining.
- A fixed-holdout sweep improved from 58.65% for generic Maia to 60.37%, 60.99%, and 61.03% with 50, 100, and 250 training games.
- Export-only RMSNorm decomposition resolves an unsupported ONNX operator. It does not alter the training network.
- A benchmark regression test proved that retained Stockfish search state could change human reference scores across model comparisons. Measurements now reset search state.
- A queue regression test proved that an expired Python worker could complete a replacement claim. Claim-conditional updates and guarded registration prevent that race.
- Maia value-head outcomes are hidden in the personal-model view because outcome calibration was not measured.

## Checks

- Regression tests failed with the old nonfinite-logit handling, old queue completion, and retained benchmark search state. They passed with the fixes.
- Native upstream parity, Python/browser encoding fixtures, ONNX parity, and real queued PostgreSQL training passed.
- Real personal-model browser inference passed on desktop and mobile with Stockfish unavailable.
- The existing timed Stockfish MultiPV API test exposed lost root lines across partial iterations. The collector now retains distinct earlier roots with their actual depth. The original API assertion and a focused unit test pass.
- Final local checks passed: 132 ML tests, 83 frontend unit tests, 30 desktop/mobile browser tests, and 62 assistant tests.
- Go formatting, vet, the full race suite, and generated opening checks passed. Frontend types, lint, and production build passed. Both Python lint suites passed. Docker Compose configuration passed.
- The deterministic assistant golden evaluation passed all 25 questions. It tests tool plumbing, not live language-model quality.
- Upstream checkpoint provisioning and checksum verification passed. Export warnings concern the legacy ONNX tracer. Shape and numerical parity tests passed despite those warnings.
- All four remote CI jobs passed for implementation revision `9299f2d`: backend, frontend, ML, and assistant. The [verified run](https://github.com/kwyj1bo/skewer/actions/runs/49480322946) includes real Maia-3 browser inference.
- No large corpus download, paid training, cloud provisioning, or model artifact publication occurred.

## Remaining limits

- Weight licensing needs clarification before public model distribution. API serving defaults to disabled, and no repository license was changed.
- Public deployment was not performed. Enabling `MAIA3_ENABLED` requires operator review and a configured checkpoint.
- Quantization, larger checkpoints, GPU/MPS deployment, LoRA, and 500/1,000/full-history data-size experiments remain unmeasured.
- The current evidence covers a few players. Small personalization gains do not establish exact imitation or playing strength.
