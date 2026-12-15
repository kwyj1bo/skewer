# Maia-3 opponent simulation

Skewer can train a personal Maia-3 policy and run it in the browser. ResNet remains available as a baseline.

Human simulation samples the learned legal move distribution. It does not consult Stockfish, force opening-book moves, reject blunders, or substitute engine moves. Model failures pause play.

Stockfish still analyzes positions, reports weaknesses, generates puzzles, and measures sampled move quality after inference. Guided ResNet practice remains an explicit alternative. It is not human simulation.

## Architecture

```mermaid
flowchart LR
    User[Opponent and time control] --> API[Go API: modelFamily=maia3]
    API --> Fetch[Go bot.fetch: public archive]
    Fetch --> DB[(Postgres: games and clocks)]
    Fetch --> Queue[ml.bot job]
    DB --> Replay[Replay complete games]
    Queue --> Replay
    Replay --> Split[Deduplicate and split chronologically]
    Split --> Train[Fine-tune Maia-3 with human moves]
    Train --> Validate[Validation stopping and temperature]
    Validate --> Test[Independent future test games]
    Test --> Export[ONNX export and parity checks]
    Export --> Registry[(bot_models: bytes, hash, metrics)]
    Registry --> Browser[Browser: history encoding and legal masking]
    Browser --> Sample[Sample human reply]
    Browser -. separate analysis .-> Stockfish[Stockfish]
```

No new inference service or message broker is required. The existing Postgres queue and model store support both families.

## Inputs and policy

The integration pins [upstream code](https://github.com/CSSLab/maia3/tree/1e13597c42d4858b7cfd7cfdae01e297263364b2) and the [official 5M checkpoint](https://huggingface.co/UofTCSSLab/Maia3-5M/tree/b6559de2398d7140b985f28fd2c19fb5e47ddabe).

Maia-3 uses square tokens, eight historical boards, rating embeddings, and a transformer with geometric attention bias. Its policy has 4,352 entries. These include queen, rook, bishop, and knight promotions.

Each historical board uses its own side-to-move perspective. Missing history repeats the earliest available board. This matches upstream UCI inference, including its alternating historical perspectives. An arbitrary starting FEN has no earlier history, so padding is unavoidable.

The 5M preset does not consume clocks or time control. Skewer preserves those fields and selects games by time control. It passes integer ratings to upstream's internal rating interpolation. Chess.com ratings retain the existing approximate +300 conversion. Missing ratings exclude a game from Maia training.

The browser encoder has a shared Python fixture. Native inference is compared with upstream UCI scoring. Legal masking includes castling, en passant, checks, and every promotion type. Terminal positions do not produce replies.

## Personalization

1. Import public finished standard games through the existing platform clients.
2. Replay both sides to reconstruct the history before each target-player move.
3. Remove malformed games and duplicate complete move sequences.
4. Split complete games into the oldest 70%, next 15%, and newest 15%.
5. Keep equal timestamps in one partition. Reject datasets that cannot form three partitions.
6. Train on the player's actual moves, including low-clock moves and underpromotions.
7. Stop on validation negative log-likelihood. Keep the base weights if tuning does not improve validation likelihood.
8. Fit temperature on validation games. Evaluate the selected policy on untouched test games.
9. Export and verify ONNX. Register immutable bytes, hashes, partition manifests, and measured results.

The default strategy trains the final two transformer blocks and policy projections. The shared geometric bias remains frozen. Head-only and full-model strategies are available for experiments. AdamW, gradient clipping, seeded shuffling, weight decay, and early stopping limit overfitting.

A model that fails the adaptation criterion remains labelled generic. A partial-history personal model requires an explicit practice selection. Full-history readiness also requires completed archive coverage. Training progress reports its stage, epoch, and completed examples.

Hashing positions does not remove repeated openings across games. Evaluation therefore separates opening positions seen in training from unfamiliar openings. Chronological partitions prevent fine-tuning leakage. They do not prove that base-model pretraining excluded those games. See the dated audit in the [results](maia3-results.md).

## Local setup

Use Python 3.12, the existing PostgreSQL/pgvector service, and the repository's Node and Go versions. CPU execution works. Local measured runs used four PyTorch threads. No GPU or paid service is required.

From `services/ml`:

```bash
uv sync --frozen
uv run python -m skewer_ml.maia_provision
export MAIA3_CHECKPOINT="$PWD/runs/maia3/maia3-5m.pt"
MAIA3_CHECKPOINT="$MAIA3_CHECKPOINT" uv run python -m skewer_ml.worker
```

The provision command downloads about 21 MB and checks the pinned SHA-256. It does not download a game corpus. Runtime jobs never download weights implicitly.

After reviewing the license section, start the Go API with `MAIA3_ENABLED=true`. Select Maia-3 in the practice setup and request training. Existing requests without `modelFamily` still select ResNet.

With Docker Compose, provision first. Set `MAIA3_ENABLED=true` and run `docker compose up --build`. The ML worker mounts `services/ml/runs/maia3` read-only. Set `MAIA3_MODEL_DIR` to use another directory. Checkpoints are not baked into the image.

| Setting | Default | Purpose |
|---|---|---|
| `MAIA3_ENABLED` | `false` | Allow Maia training requests and model downloads through the API |
| `MAIA3_CHECKPOINT` | unset | Local official checkpoint for the ML worker |
| `MAIA3_STRATEGY` | `last2` | `head`, `last2`, or `full` |
| `MAIA3_EPOCHS` | `6` | Maximum epochs before validation stopping |
| `MAIA3_JOB_TIMEOUT_SECONDS` | `1800` | Training budget checked at progress boundaries |
| `TORCH_THREADS` | `4` | ML worker CPU threads |

## Export and resources

ResNet's quantization path cannot be reused directly. Maia has different inputs and operators. The export uses a separate FP32 path. An export-only copy replaces RMSNorm with equivalent arithmetic because the legacy exporter lacks that operator. The original training model stays unchanged.

Registration requires close native/ONNX legal logits and identical most-likely legal moves on the export validation sample. Tests also cover history, both colors, castling, en passant, and underpromotions. Desktop and mobile browser tests run an actual exported model with Stockfish unavailable.

The FP32 export is about 21.1 MB. Browser sessions load lazily. The cache retains two idle models and never releases a session during active inference. More than two concurrent active sessions can temporarily exceed that bound.

Quantization, larger checkpoints, CUDA, and MPS are not validated deployment paths here. They must pass measured parity and fidelity checks before use. CPU PyTorch and browser/CPU ONNX are the tested paths.

## Licensing and deployment boundary

The [upstream source license](https://github.com/CSSLab/maia3/blob/1e13597c42d4858b7cfd7cfdae01e297263364b2/LICENSE) is AGPL-3.0. This integration imports that Python package directly. It does not assume a process boundary removes license obligations.

AGPL distribution provisions require the applicable notices, license terms, and corresponding source. Section 13 also requires a source offer when users interact remotely with a modified covered program. Review the scope of the combined deployment before enabling public access.

The weight repository has no separate license file or machine-readable license declaration at the pinned revision. Its card refers readers to the code repository. The card's CC BY 4.0 statement concerns the paper. It is not a confirmed independent grant for the weights.

Clarify permission for weight use, fine-tuning, conversion, and redistribution before a public release of models. This change does not relicense Skewer. It commits neither official weights nor derived checkpoints. Maia model serving is disabled by default. Enabling it is an operator decision after this review, not evidence that licensing has been resolved.

The [2020 personalization paper](https://arxiv.org/abs/2008.10086) supports the earlier research direction. Maia-3's architecture is described in [Chessformer](https://arxiv.org/abs/2605.19091). Neither paper's publication license replaces the software or weight license.

## Limits

- Personalization gains are small and vary by opponent. Validation improvements can fail to generalize.
- The model approximates choices. It cannot reproduce a person's exact decisions or establish an Elo rating.
- The preset cannot condition directly on remaining clock time. Separate time-control datasets only approximate those differences.
- Sparse game histories and missing ratings limit training. The UI exposes failures and generic models.
- Engine quality measurements use a small fixed-node sample. They do not measure full-game playing strength.
- Observed report statistics remain separate from model estimates. No new speculative personality labels are introduced.
