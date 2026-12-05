# ML research and experiment plan

[Phase 0 blueprint](BLUEPRINT.md)

**Question.** Can a model trained on normal HDFS block sequences rank abnormal blocks above ordinary ones on a later period? The first milestone is a reproducible CPU baseline and held-out report. The later custom sequence model must earn its place on the same protocol. Dataset use is subject to the [acquisition gate](DATASETS.md).

## How the dataset is used

| Partition | What it controls | Output |
|---|---|---|
| Training · earliest period | Fit the parser, vocabulary and transition model using normal blocks. | Frozen templates and model parameters. |
| Validation · middle period | Score labeled blocks, measure errors and select the alert threshold. | Fixed decision threshold. |
| Test · latest period | Apply the frozen pipeline to untouched blocks. | Held-out quality report. |

Each block is one labeled example. A log line contributes to its block's sequence. The chronological boundaries below prevent a block from contributing information to two periods.

## Build one sequence per block

Parse time and block ID from raw HDFS_v1 records. Join the distributed labels by block. Report unmatched/ambiguous IDs and invalid timestamps. Exclude multi-block lines for this baseline and count them. Sort within each block by timestamp and original line offset. Mask instance-specific values including block ID from model inputs.

## Split whole blocks by time

Select chronological boundaries near 70% and 85% of ordered block start times, keeping tied times together. Assign whole blocks to train, validation and test only when their entire time extent falls within one period. Purge crossing blocks before constructing windows. Report actual counts, date ranges, class prevalence, purged blocks and hashes of the disjoint ID sets. If a held-out partition lacks either class, record the protocol as infeasible and design a new split before scoring.

## Learn templates on the training period

Fit Drain3 templates and vocabulary on normal training blocks only. Freeze parser state for validation/test, map unmatched events to an unknown token and record unknown rates. Save parser snapshot and preprocessing configuration.

## Fit the baseline and select a threshold

Fit a smoothed first-order template transition model on normal blocks, including start/end tokens and an unknown bucket. Score each block by the maximum negative log transition probability. Record smoothing, sequence-length effects and examples of unseen transitions. Select the alert threshold maximizing block F1 on validation, breaking ties toward fewer false alarms. Freeze it before test.

## Compare the custom sequence model

Compare a compact PyTorch next-event Transformer on identical splits and aggregation. Fix context length, seed set, compute budget and tuning range in the run manifest before training. Later compare LSTM/DeepLog-style sequences and fine-tune a compact Hugging Face model for labeled semantic tasks. Revalidate on controlled Demo sessions before application use.

## Report quality and operating cost

Report block precision, recall, F1, confusion counts, prevalence and PR-AUC (average precision definition), with group-bootstrap uncertainty where feasible. Report false alerts per observed hour with one alert per block. HDFS labels describe blocks. Measure onset-to-first-alert delay only on controlled runs with independent onset labels. Benchmark parser plus scorer CPU p50/p95 latency, throughput and peak memory with batch size and hardware. All measured values await experiments.

## Reproduce the experiment

Track dataset/split hashes, code revision, dependencies, parser, parameters, seeds, hardware, runtime, threshold, metrics and error slices in MLflow. Store checksummed artifacts privately. Check determinism and compare false positives by template rarity and length. Reserve the locked test set for final evaluation. If test feedback drives redesign, obtain a new holdout for the next release claim.

## Later evaluation and promotion

Later phase gates include metric Isolation Forest and LSTM autoencoder comparison, forecast MAE/RMSE and interval coverage, correlation precision/recall at K, and top-1/top-3 root-cause ranking on independently recorded faults. Candidate models run in shadow, then canary after human review. Record approval and previous version for rollback. Monitor new templates, drift, latency and engineer feedback. Promotion thresholds and serving budget require measurement and owner review.
