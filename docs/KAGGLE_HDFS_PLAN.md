# Kaggle Experiment Plan: LogHub HDFS_v1 Log Anomaly Detection

[Dataset acquisition & licensing](DATASETS.md) · [ML experiment design](ML_DESIGN.md)

> **Scope**: This plan covers the first offline log anomaly experiment on LogHub `HDFS_v1`. No dataset download, model training, or hyperparameter tuning runs until the data-preparation preflight report is reviewed and approved.

---

## 1. Dataset Source, Conflicting Usage Language & Rights Policy

* **Source & Archive Identity**: LogHub `HDFS_v1` from Zenodo collection v8 (`DOI: 10.5281/zenodo.8196385`), `HDFS_v1.zip` (pinned MD5: `76a24b4d9a6164d543fb275f89773260` in [fetch.sh](../ml/fetch.sh)), containing `HDFS.log` and `anomaly_label.csv`.
* **Required Attribution**:
  * Xu et al., *Detecting Large-Scale System Problems by Mining Console Logs* (SOSP 2009).
  * Zhu et al., *Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics* (ISSRE 2023).
* **Conflicting Usage Language**:
  * The Zenodo deposit's machine-readable rights field lists **CC BY 4.0**, which ordinarily permits broad reuse and redistribution with attribution.
  * However, both the Zenodo deposit description and the upstream `logpai/loghub` repository `LICENSE` (`LOGHUB-LICENSE`) restrict usage to **research or academic purposes**, require explicit attribution to LogHub, and require the upstream notice to accompany any copies.
  * Some raw source records also retain original infrastructure identifiers.
* **Project Rights Posture**:
  * **Private & Academic Only**: Keep the Kaggle dataset, notebook, and local `.local/hdfs/` directory strictly **private** and scoped to internal research/academic evaluation.
  * **Notice & Attribution**: Retain `LOGHUB-LICENSE` alongside `HDFS_v1.zip` and include the Xu et al. (2009) and Zhu et al. (2023) citations in all reports.
  * **Uncleaved Uses**: Commercial use, redistribution of raw logs or labels, and public release of derived artifacts (Drain3 templates, vocabularies, trained checkpoints, or model weights) remain **uncleared** and are prohibited without separate legal/owner clearance. Only code, synthetic tests, and aggregate evaluation metrics belong in the git repository.

---

## 2. Kaggle Notebook Setup

* **Visibility**: Private Kaggle Notebook (and Private Kaggle Dataset if `HDFS_v1.zip` is attached directly after MD5 verification).
* **Compute**:
  * **CPU**: Data preparation ([prepare.py](../ml/prepare.py)), preflight ([preflight.py](../ml/preflight.py)), and Drain3 transition baseline ([baseline.py](../ml/baseline.py)).
  * **GPU (T4 x1 or P100)**: Compact PyTorch sequence Transformer training and validation scoring.
* **Pinned Dependencies**:
  * Baseline & prep: `drain3==0.9.11`, `cachetools==4.2.1`, `jsonpickle==1.5.1` ([requirements.txt](../ml/requirements.txt)).
  * Candidate DL: `torch`, `numpy`, `scikit-learn`.
* **Determinism**: Fix `random`, `numpy`, `torch`, and `PYTHONHASHSEED`; record `archive_sha256`, `label_sha256`, `preparation_sha256`, `implementation_sha256`, package versions, and hardware specs in the run manifest.

---

## 3. Preprocessing & Leakage-Safe Chronological Split

Executed via [prepare.py](../ml/prepare.py):

1. **Line Parsing & Masking (`parse`)**:
   * Parse UTC timestamp (`%y%m%d%H%M%S`), severity, and message body.
   * Extract `blk_<id>`; exclude and count `no_block`, `multiple_blocks`, `invalid_header`, and `invalid_time` lines.
   * Mask instance-specific values (`blk_-?\d+`, IPv4/port, `/[\w./:-]+` paths, and remaining integers) to `<v>` before template learning.
2. **Whole-Block Grouping (`build`)**:
   * Join against `anomaly_label.csv` (`Normal` = `0`, `Anomaly` = `1`), failing closed on invalid or duplicate labels.
   * Sort events within each block chronologically by `(ts, rowid)`.
3. **Chronological Split & Purge (`partition`)**:
   * Order blocks by `start` timestamp; set `val_start` at the **70th percentile** and `test_start` at the **85th percentile**.
   * Assign whole blocks strictly contained in each period:
     * `train`: `end < val_start`
     * `validation`: `start >= val_start AND end < test_start`
     * `test`: `start >= test_start`
     * `purged`: any block whose `[start, end]` crosses `val_start` or `test_start` is **excluded** so no block spans two periods.
   * **Test Set Lock**: Keep `test` completely untouched during template fitting, model selection, score-aggregation selection, and threshold tuning.

---

## 4. Data-Preparation Preflight (Gate Before Training)

Run [preflight.py](../ml/preflight.py) on `blocks.sqlite` and review its output **before** training or tuning any model. The preflight reports:

1. **Excluded Lines**: Counts and percentages of `multiple_blocks`, `no_block`, `invalid_header`, `invalid_time`, `unlabeled_lines`, and `labels_without_events` relative to `raw_lines`.
2. **Per-Split Block Counts & Class Prevalence**: `train`, `validation`, `test`, and `purged` block counts, normal vs. anomaly counts, anomaly prevalence (`%`), UTC time ranges, elapsed hours, and `block_ids_sha256`.
3. **Purged-Block Percentage**: `purged / total_blocks * 100` and feasibility check (confirming both `validation` and `test` contain both normal and anomalous blocks).
4. **Block-Length Distribution**: Min, median, p95, and max event counts per block per split to establish length-group boundaries.

---

## 5. Baseline & Candidate Models

1. **Baseline — Drain3 + First-Order Smoothed Transition Model ([baseline.py](../ml/baseline.py))**:
   * Fit `Drain(depth=4, sim_th=0.4, max_children=100)` **only on distinct masked messages from normal (`label=0`) training blocks**, then freeze parser state.
   * Fit Laplace-smoothed (`+1`) bigram transitions over `[START, *tokens, END]`, mapping unseen validation/test events to `UNKNOWN` (`0`).
2. **Candidate — Compact PyTorch Next-Event Sequence Transformer**:
   * Use the exact same frozen Drain3 template vocabulary (`START`, `END`, `UNKNOWN`, `1..V`) and identical `train` / `validation` / `test` splits.
   * Architecture: Token embedding + positional encoding → compact Transformer Encoder (2–4 layers, 4 attention heads, `d_model=128`, `dim_feedforward=256`, dropout `0.1`).
   * Train self-supervised on `train` normal (`label=0`) blocks only (next-event cross-entropy loss), with early stopping on `validation` loss / PR-AUC.

---

## 6. Block-Length Analysis & Score Aggregation

Because longer blocks have more events (more opportunities for a single high-surprise transition), unnormalized `max` scoring can inflate false positives on long normal blocks. On `validation` (and once on `test` for the final frozen model), compare three block-level score aggregations:

1. **`max`**: $\max_{i=1..N} s_i$ — captures single-event anomalies; baseline default.
2. **`top-k` mean** ($k \in \{3, 5\}$, using $\min(k, N)$): $\frac{1}{\min(k, N)} \sum_{i=1}^{\min(k, N)} s_{(i)}$ — reduces single-line noise sensitivity.
3. **Length-normalized score**: compare extreme-value length adjustment $\max_{i=1..N} s_i - \log N$ (or mean NLL $\frac{1}{N}\sum_{i=1}^N s_i$) to test whether length normalization reduces false alarms on long blocks without hurting recall.

**Stratified Reporting**: Report Precision, Recall, F1, PR-AUC, and False Positive Rate (`FP / (FP + TN)`) **overall and stratified by block-length group** (e.g., `1–10`, `11–20`, `21–30`, `31+` events, or quartiles determined from the preflight distribution).

---

## 7. CPU Latency Budget, Tie-Breaking & Validation Selection

* **CPU Latency Budget**:
  * Target **CPU `p95` inference latency ≤ 10 ms/block** (batch size 1, including Drain3 lookup + sequence scoring) so a single CPU worker can sustain > 100 blocks/s without GPU dependency.
  * Any candidate exceeding **25 ms/block `p95`** on CPU is disqualified from promotion regardless of validation score.
* **Tie-Breaking Rules**:
  1. **Between models**: Select the model with higher `validation` **PR-AUC (average precision)**. If two models are within **0.002 PR-AUC**, prefer the one with higher `validation` **F1**; if still tied within **0.002 F1**, prefer the **simpler / lower-latency model** (Drain3 transition baseline over Transformer).
  2. **Between scoring aggregations (`max`, `top-k`, length-normalized)**: Select the aggregation with highest `validation` **PR-AUC** (breaking ties by higher `validation` F1, then lower raw `FP` count in the `32+` length group).
  3. **Between decision thresholds**: Maximize `validation` **F1**, breaking exact ties toward **fewer false positives** (higher threshold).
* **Tuning**: Tune Transformer hyperparameters, score aggregation (`max` vs `top-k` vs length-normalized), and the F1-maximizing decision threshold **exclusively on `train` and `validation`**.
* **Final Test Pass**: Once the winning model, scoring method, and threshold are reviewed and frozen, run **one** evaluation pass on `test` with 500-replicate block-level multinomial bootstrap 95% confidence intervals, plus CPU `p50`/`p95` latency and peak RSS benchmarks.

---

## 8. Files & Results to Bring Back to VS Code

* **Commit to Git (code & aggregate reports only)**:
  * `ml/transformer.py` (PyTorch model, training, length-stratified evaluation, and CPU benchmark CLI).
  * `docs/HDFS_EXPERIMENT_REPORT.md` (preflight summary, baseline vs. Transformer validation comparison, block-length analysis, single-pass test results with 95% CIs, CPU latency/memory benchmarks).
  * Synthetic unit tests in `tests/` for the Transformer pipeline and score aggregations.
* **Keep Private in `.local/hdfs/` (gitignored)**:
  * `LOGHUB-LICENSE`, `blocks.sqlite`, `model.json`, `transformer_checkpoint.pt`, `transformer_config.json`, `evaluate.json`, `benchmark.json`.
