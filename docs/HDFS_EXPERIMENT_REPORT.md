# LogHub HDFS_v1 Experiment Report (Phase 3)

**Status**: Held-out test evaluation completed on Kaggle (`4 December 2026`).  
**Rights**: Private academic/research evaluation under LogHub terms (`LOGHUB-LICENSE`; Zenodo `8196385` v8). Raw data, templates, and weights remain private in `.local/hdfs/`. Citations: Xu et al. (SOSP 2009), Zhu et al. (ISSRE 2023).

---

## 1. Data-Preparation Preflight

* **Archive**: `HDFS_v1.zip` (MD5 `76a24b4d9a6164d543fb275f89773260`, SHA-256 `04f919f2185821f23f045dca611a7586429bdabc601bd7b43f30005f8e289b01`).
* **Lines**: `11,175,629` raw lines -> `11,175,629` accepted lines (`0` excluded, `0.0%`).
* **Blocks**: `575,061` total blocks -> `81,201` purged crossing boundaries (**14.1204%**), `493,860` retained.

| Split | Blocks | Normal | Anomalies | Prevalence | Elapsed Hours | Length (`min / med / p95 / max`) |
|---|---:|---:|---:|---:|---:|---|
| **train** | 357,136 | 345,462 | 11,674 | 3.2688% | 33.4233 h | `2 / 19.0 / 31 / 298` |
| **validation** | 50,456 | 49,485 | 971 | 1.9244% | 2.5397 h | `2 / 19.0 / 19 / 277` |
| **test** | 86,268 | 85,152 | 1,116 | 1.2936% | 2.7131 h | `2 / 13.0 / 19 / 273` |

---

## 2. Validation Comparison (Drain3 Baseline vs. Causal Transformer)

Both models used the same frozen Drain3 parser and vocabulary (`17` templates, fitted only on the `345,462` normal training blocks; validation unknown event rate `0.000656`).

| Model | Scoring | PR-AUC | F1 | Precision | Recall | Threshold | TP / FP / FN | FP/hr (2.54 h) | CPU p50 / p95 (ms) |
|---|---|---:|---:|---:|---:|---:|---|---:|---|
| **Baseline** | `max` | 0.981407 | 0.939426 | 0.970362 | 0.910402 | 9.927015 | 884 / 27 / 87 | 10.63 | 0.0677 / 0.0764 |
| **Baseline** | `len_norm` | 0.966964 | 0.937400 | 0.975501 | 0.902163 | 8.025557 | 876 / 22 / 95 | 8.66 | 0.0677 / 0.0764 |
| **Baseline** | `mean` | 0.913209 | 0.890608 | 0.960667 | 0.830072 | 2.495163 | 806 / 33 / 165 | 12.99 | 0.0677 / 0.0764 |
| **Baseline** | `top3` | 0.671829 | 0.723647 | 0.598250 | 0.915551 | 4.679128 | 889 / 597 / 82 | 235.07 | 0.0677 / 0.0764 |
| **Transformer** | **`len_norm`** | **0.997440** | 0.990807 | 0.982776 | 0.998970 | **6.752521** | 970 / **17** / 1 | **6.69** | 1.8244 / **2.0649** |
| **Transformer** | `max` | 0.977588 | **0.991828** | 0.983789 | 1.000000 | 10.025933 | 971 / **16** / 0 | **6.30** | 1.8244 / **2.0649** |
| **Transformer** | `top3` | 0.964151 | 0.963294 | 0.929187 | 1.000000 | 4.012716 | 971 / 74 / 0 | 29.14 | 1.8244 / **2.0649** |
| **Transformer** | `mean` | 0.953739 | 0.924242 | 0.973774 | 0.879506 | 1.274998 | 854 / 23 / 117 | 9.06 | 1.8244 / **2.0649** |

### Validation Length-Group Analysis
* **`2–10`** (`720` blocks, `0` normal, `720` anomalies): `0` FPs; FPR is **`N/A`** (zero normal denominator).
* **`11–19`** (`49,348` blocks, `63` anomalies): Transformer `len_norm` reduced FPs to `4` (`FPR = 0.000081`) vs. Baseline `max` `12` (`FPR = 0.000243`).
* **`20–31`** (`384` blocks, `198` normal, `186` anomalies): Accounted for **`13` of the winner's `17` false positives** (`13 / 198` normal blocks, `FPR = 0.065657`).
* **`32+`** (`4` blocks, `2` normal, `2` anomalies): Baseline `max` flagged both normal blocks (`2` FPs, `FPR = 1.0`), whereas Transformer `len_norm` and `max` had `0` FPs (`FPR = 0.0`).

**Frozen Selection**: `CausalLogTransformer` + `len_norm` ($\max s_i - \log N$, where $N$ is the number of events in the block) + exact threshold `6.787371943987393` (`>=`). Meets the `<= 10 ms/block` CPU `p95` budget (`2.0649 ms/block`) and achieved the highest validation PR-AUC (`0.997440`).

---

## 3. Single-Pass Held-Out Test Results (`86,268` blocks, `2.7131` hours)

| Metric | Value | 95% Block Bootstrap CI (500 replicates) |
|---|---:|---|
| **PR-AUC (Average Precision)** | **0.990747** | `[0.987683, 0.993393]` |
| **F1** | **0.939241** | `[0.929614, 0.949725]` |
| **Precision** | **0.887560** | `[0.870150, 0.907333]` |
| **Recall** | **0.997312** | `[0.993739, 1.0]` |
| **Confusion Matrix** | `TP = 1,113` · `FP = 141` · `FN = 3` · `TN = 85,011` | — |
| **False Alerts / Hour** | **51.97** (`141` FPs / `2.7131` h) | — |

### Test Length-Group Breakdown

| Length Group | Blocks | Normal | Anomalies | FP | FPR |
|---|---:|---:|---:|---:|---:|
| **`2–10`** | 777 | 0 | 777 | 0 | `N/A` |
| **`11–19`** | 84,839 | 84,725 | 114 | 88 | `0.001039` |
| **`20–31`** | 647 | 423 | 224 | 53 | `0.125296` |
| **`32+`** | 5 | 4 | 1 | 0 | `0.0` |

---

## 4. Provenance Reconciliation & Earlier Run History

Three Kaggle runs were executed on the same `blocks.sqlite` chronological splits (`train`: `357,136`, `validation`: `50,456`, `test`: `86,268`):

| Run | Validation `len_norm` Threshold (`>=`) | Test PR-AUC | Test F1 | Test TP / FP / FN | Status |
|---|---|---:|---:|---|---|
| **Run 1 (earlier)** | `7.353408248687842` | `0.990857` | `0.943476` | `1,110 / 127 / 6` | Superseded (artifacts not imported) |
| **Run 2 (earlier)** | `6.752520869768643` | `0.990716` | `0.938844` | `1,113 / 142 / 3` | Superseded (artifacts not imported) |
| **Run 3 (imported)** | `6.787371943987393` | `0.990747` | `0.939241` | `1,113 / 141 / 3` | **Registered in `model_versions` (`SHADOW_UNVERIFIED_RUN_ID`)** |

* **Artifact Binding (Run 3)**:
  * `.local/hdfs/frozen_bundle.json`: SHA-256 `7f4fbca50fa0d0fae5f2d9d440d50224678e3f7463a476a1faab31cb62786e6e`
  * `.local/hdfs/transformer_val.pt`: SHA-256 `481034aca47e81b661d21146ad9a1618db6a39093b68bc856980d64892024c98`
  * `.local/hdfs/test_report.json`: SHA-256 `aa110590f6b041b661d21146ad9a1618db6a39093b68bc856980d64892024c98`
* **Reconciliation Note**: `frozen_bundle.json` and `test_report.json` carry the exact same `threshold_exact` (`6.787371943987393`) and `comparison` (`>=`), and `transformer_val.pt` reproduces all 3 `sample_parity` scores in `frozen_bundle.json` within `< 1e-6`. Because `frozen_bundle.json` does not embed a Kaggle notebook `run_id` and all three runs evaluated the same `86,268`-block holdout, the registry entry is marked `SHADOW_UNVERIFIED_RUN_ID` (`provenance.run_id = null`) and model selection remains tied to `validation`.
* **Parity Gap Note**: All 3 Kaggle `sample_parity` blocks in `frozen_bundle.json` were normal (`pred=0`). Locally, a labeled `Anomaly` block (`-3102267849859399193`) extracted from `HDFS_v1.zip` scored `10.960874` (`pred=1 >= 6.787372`), and the `>=` boundary is unit-tested directly.

