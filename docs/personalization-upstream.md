# Upstream personalization research

Verified on December 15, 2026. This document separates upstream facts from proposed Skewer experiments. It does not report new Skewer benchmark results.

## Official Maia-3 models

The [official registry](https://github.com/CSSLab/maia3/blob/1e13597c42d4858b7cfd7cfdae01e297263364b2/maia3/model_registry.py) defines three production sizes and a 3M ablation. All use eight transformer blocks, eight boards, and 128-dimensional rating embeddings. The released presets disable clock inputs.

| Model | Width | Attention heads | GAB intermediate width | GAB per-square width | Checkpoint bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5M | 256 | 8 | 64 | 0, pooled | 20,968,049 |
| 23M | 512 | 16 | 128 | 32 | 91,799,307 |
| 79M | 1,024 | 32 | 128 | 32 | 315,651,851 |
| 3M ablation | 192 | 6 | 64 | 0, pooled | Not measured here |

The 23M and 79M models change GAB structure as well as width. A loader must apply each complete registry preset. Changing only transformer width is incorrect.

The [upstream model](https://github.com/CSSLab/maia3/blob/1e13597c42d4858b7cfd7cfdae01e297263364b2/maia3/models.py) concatenates both rating embeddings with each square's board features. It projects those features before the transformer. The policy uses source and destination projections with separate promotion scores. Its vocabulary has 4,352 entries.

The native rating embedding is a learned interpolation between two vectors. It is not a player identity table. The source offers no ready-made player adaptation API. Follow the exact source arithmetic during parity checks rather than inferring semantics from endpoint variable names.

### Checkpoint pins

The [Hugging Face API](https://huggingface.co/api/models/UofTCSSLab/Maia3-23M?blobs=true) supplies repository revisions, file sizes, and LFS checksums. These values were read without downloading larger weights.

| Model | Repository | Revision | SHA-256 |
| --- | --- | --- | --- |
| 5M | [UofTCSSLab/Maia3-5M](https://huggingface.co/UofTCSSLab/Maia3-5M) | `b6559de2398d7140b985f28fd2c19fb5e47ddabe` | `ba14208b2992d85502f5fb501934abf6aaaeb355e9f3fdf90e326911f562524f` |
| 23M | [UofTCSSLab/Maia3-23M](https://huggingface.co/UofTCSSLab/Maia3-23M) | `51a0145a8178046f7de23119160b136672deeb2b` | `bce6cd1af5f0399ac7eed33fabb7a6a2ef6193662c2740f262bf93af7bfb3569` |
| 79M | [UofTCSSLab/Maia3-79M](https://huggingface.co/UofTCSSLab/Maia3-79M) | `a107d6ceb7b298cb04ae1da4edffe2939858b894` | `3fc6181d5db789b45a15305732148757ae74efa3e0028e81ba335b462dac45c2` |

## Training dates and comparisons

The [Chessformer paper](https://arxiv.org/html/2605.19091v1#S4.SS1) states that Maia-3 training uses Lichess blitz games from January 2023 through July 2025. Its main benchmark uses 884,049 positions from 2022. That benchmark excludes early moves and positions after a player first falls below 30 seconds.

The paper reports 55.4%, 56.6%, and 57.1% move accuracy for 5M, 23M, and 79M. These are upstream benchmark results. They are not expected Skewer results or evidence of individual personalization.

For a conservative new Skewer test, use games after July 31, 2025. This avoids the documented training period but does not independently prove checkpoint corpus membership. Preserve exact game identifiers and UTC dates. Keep prior Skewer evaluation games in a development exclusion manifest. Select complete new games before looking at labels or metrics.

The paper appeared on May 18, 2026. Maia4All's public release appeared on December 2, 2026. Both dates precede this research date. Do not confuse publication dates with training cutoffs.

## Maia and Maia-2

[Learning Models of Individual Behavior in Chess](https://arxiv.org/abs/2008.10086) studies individual adaptation of the original Maia. It is a KDD 2022 paper, not the Maia-3 architecture paper. It establishes that predicting human decisions differs from maximizing engine strength. It does not establish that every later architecture supports the same adaptation method.

[Maia-2](https://arxiv.org/abs/2409.20553) adds skill-aware attention to a shared model. Its [official implementation](https://github.com/CSSLab/maia2) supports rapid and blitz checkpoints and CPU, MPS, and CUDA execution. The current source license is MIT. Weight license and provenance still need separate checks before redistribution.

## What Maia4All actually does

Research used [CSSLab/maia4all at c20dd04125068394ca03f44b4132ddbe7837a5e3](https://github.com/CSSLab/maia4all/tree/c20dd04125068394ca03f44b4132ddbe7837a5e3). Its release documents a reproducible extension of the paper, not an exact replay. The available base has five CNN residual blocks. The paper's older checkpoint is unavailable.

The [model source](https://github.com/CSSLab/maia4all/blob/c20dd04125068394ca03f44b4132ddbe7837a5e3/src/maia4all/model.py) uses an 18-channel board, a CNN, eight learned feature tokens, and two transformer blocks. It predicts 1,880 move indices. Two 128-dimensional conditioning vectors are concatenated. Each attention layer projects this conditioning into its queries.

The [personalization source](https://github.com/CSSLab/maia4all/blob/c20dd04125068394ca03f44b4132ddbe7837a5e3/src/maia4all/personalization.py) implements three steps:

1. Initialize 1,100 prototype player vectors from population skill embeddings.
2. Train the shared policy and prototype vectors together during enrichment.
3. Freeze the shared policy and optimize one 128-dimensional vector for each new player.

The released policy applies the same personal vector to both conditioning slots. It does not separately infer an unknown game opponent's identity. A strength initialization clones the player's existing rating embedding.

The [matching network](https://github.com/CSSLab/maia4all/blob/c20dd04125068394ca03f44b4132ddbe7837a5e3/src/maia4all/matching.py) uses before-and-after move histories. It processes complete 400-position windows and predicts prototype identity. Average logits across windows select ten prototypes. Their softmax weights produce a weighted embedding initialization.

The [released configuration](https://github.com/CSSLab/maia4all/blob/c20dd04125068394ca03f44b4132ddbe7837a5e3/configs/paper.json) also uses an initialization penalty and a mixture with generic Maia-2. Both are explicit extensions. Its reported prototype results cannot be attributed to embeddings alone.

The [data card](https://github.com/CSSLab/maia4all/blob/c20dd04125068394ca03f44b4132ddbe7837a5e3/DATA_CARD.md) describes 2023 rated blitz games. It filters openings and low-clock positions. It orders positions chronologically but holds out fixed position counts. Packaged game identifiers and dates are null. Therefore, the package cannot directly establish Skewer's required complete-game partition boundaries. Do not substitute this dataset for a fresh Maia-3 test: 2023 overlaps Maia-3's documented training period.

## Compatible Skewer experiments

These are proposals, not upstream Maia-3 capabilities or completed results.

| Approach | Smallest useful implementation | Main requirement |
| --- | --- | --- |
| Rating-slot vector adaptation | Optimize a 128D residual to the active player's existing embedding | Freeze the model, regularize the residual, validate against generic weights |
| Population player vectors | Train a shared projection and vectors on a disjoint development cohort | Hold out whole players to test adaptation to unseen identities |
| Context adapter | Feed available time control and clock features through a zero-initialized residual | Train the adapter across games with missing-value indicators |
| LoRA | Adapt selected linear weights at rank 2 or 4 | Compare with the same data and update budget as partial tuning |
| Historical mixture | Shrink training-only move counts toward the neural distribution | Tune prior strength on validation games and report repeated versus unseen positions |

Rating-slot adaptation uses an input pathway the pretrained network already understands. It is a compact baseline, not a claim of a learned style space. Freezing a random new conditioning projection would prevent useful learning. A new projection and identity vectors must train together across a population.

A 128D FP32 vector uses 512 raw bytes. A pair uses 1,024 bytes. File metadata and shared projection weights add storage. Training speed still includes a backward pass through the frozen network. Small parameter count does not imply cheap adaptation.

A low-dimensional player vector with a learned projection can test 16, 32, or 64 dimensions. Train that projection on development players. Freeze it before adapting untouched evaluation players. Do not compare separate dimensions after inspecting final test accuracy.

[LoRA](https://arxiv.org/abs/2106.09685) trains low-rank weight updates while freezing base weights. Its language-model evidence does not guarantee chess improvements. Merge updates into a copy for ordinary ONNX export. Retain compact deltas for storage comparisons. Maia-3's packed attention projection needs explicit handling rather than assuming every query projection is an `nn.Linear` module.

[Temperature scaling](https://proceedings.mlr.press/v70/guo17a.html) fits a scalar to improve probability calibration. Fit it only on validation games. Positive scalar temperature preserves move ordering, so it cannot improve a single model's top-1 accuracy. Mixtures can change ordering and need separate ablations.

## Licenses and deployment boundaries

The [Maia-3 source license](https://github.com/CSSLab/maia3/blob/1e13597c42d4858b7cfd7cfdae01e297263364b2/LICENSE) is AGPL-3.0. The [5M card](https://huggingface.co/UofTCSSLab/Maia3-5M/blob/b6559de2398d7140b985f28fd2c19fb5e47ddabe/README.md) and [23M card](https://huggingface.co/UofTCSSLab/Maia3-23M/blob/51a0145a8178046f7de23119160b136672deeb2b/README.md) defer weight licensing to the source repository. Their CC BY reference covers the paper. Neither has a standalone weight license file or machine-readable license field.

The [79M card](https://huggingface.co/UofTCSSLab/Maia3-79M/blob/a107d6ceb7b298cb04ae1da4edffe2939858b894/README.md) explicitly states AGPLv3. This differs from the smaller cards. Preserve the existing distribution gate. Do not silently resolve this inconsistency by changing Skewer's license.

The [Maia4All source](https://github.com/CSSLab/maia4all/blob/c20dd04125068394ca03f44b4132ddbe7837a5e3/LICENSE) is GPL-3.0. Its [asset repository](https://huggingface.co/datasets/lilvjosephtang/maia4all/tree/0241c525292b82483d5db45f1c988a7c73c6bcd3) declares GPL-3.0 for checkpoints, embeddings, and packaged data. It also contains a Maia-2 base checkpoint. Preserve asset-specific provenance rather than assuming the MIT source license covers every derived artifact.

[Lichess database exports](https://database.lichess.org/) are CC0. That does not give an unrestricted license to unrelated website content. Public Chess.com archive access also does not itself establish unrestricted redistribution rights. Keep downloaded histories local and follow each API's published limits.

## Source access limits

The OpenReview paper page required browser verification during this research. Maia4All details above were checked against its public source, data card, and training instructions. Do not represent them as an independent replication of paper results. No Maia4All datasets or weights were downloaded for this research.
