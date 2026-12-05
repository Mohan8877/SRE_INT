# Phase 4 Metric Intelligence Report (Issues 4.1 & 4.2)

**Status**: Single-pass held-out test evaluation completed (`5 December 2026`).  
**Dataset**: `.local/metrics_phase4_v2/` (`19` independent runs on `orders-api`, `2 s` intervals, `44 s` per run, `418` total intervals, `0` missing intervals, `7,393` requests, `0` errors).

---

## 1. Validation Model Selection (Train & Validation Only)

Fitted on `6` healthy training runs (`3x normal`, `3x high_traffic` = `126` intervals / `102` `W=5` windows) and selected on `6` validation runs (`2x normal`, `2x high_traffic`, `2x delay_fault` = `102` `W=5` windows, `16` fault positives):

### Issue 4.1 — Anomaly Detection (Validation)
| Model | Threshold | PR-AUC | Precision | Recall | F1 | TP / FP / FN / TN |
|---|---:|---:|---:|---:|---:|---|
| **Compact Isolation Forest (`3d`)** | `0.7051` | **0.8874** | **0.9333** | 0.8750 | **0.9032** | **`14 / 1 / 2 / 85`** |
| **Mean-Latency Threshold** | `394.1418` | 0.7957 | 0.8750 | 0.8750 | 0.8750 | `14 / 2 / 2 / 84` |
| **LSTM Autoencoder (`W=5`)** | `1.6617` | 0.6719 | 0.7778 | 0.8750 | 0.8235 | `14 / 4 / 2 / 82` |

### Issue 4.2 — Next-Interval Forecasting (Healthy Validation Runs)
| Metric | Selected Model | Validation MAE | Validation RMSE | 90% PI Coverage |
|---|---|---:|---:|---:|
| **`latency_mean_ms`** | **GRU Forecaster** (beats Persistence `21.285 / 29.992`) | **17.975** | **21.945** | **0.9375** |
| **`request_count`** | **Persistence** (beats GRU `0.296 / 0.467`) | **0.062** | **0.306** | `N/A` |

**Frozen Choices**:
1. **Anomaly Detector**: `Compact Isolation Forest (3d)` (`StandardScaler` + `IsolationForest(n_estimators=200, random_state=2026)`), exact validation threshold `0.7051194724881082` (`>=`).
2. **Latency Forecaster**: `GRUForecaster` (`hidden=32`) with empirical `[q05, q95]` residual intervals from healthy training windows.
3. **Request Volume Forecaster**: `Persistence` ($\hat{y}_{t+1} = y_t$).

---

## 2. Single-Pass Held-Out Test Results (`6` Reserved Test Runs)

### Anomaly Detection (`Compact Isolation Forest (3d)`, threshold `0.7051`)
| Evaluation Scope | Intervals / Windows | PR-AUC | Precision | Recall | F1 | TP / FP / FN / TN |
|---|---:|---:|---:|---:|---:|---|
| **Matched `W=5` (`t >= 10 s`)** | 102 (16 pos) | **0.8147** | 0.8333 | 0.6250 | 0.7143 | `10 / 2 / 6 / 84` |
| **Full-Run (`t >= 2 s`)** | 126 (16 pos) | **0.8079** | 0.8333 | 0.6250 | 0.7143 | `10 / 2 / 6 / 108` |

* **Per-Run Test Diagnostics (`t >= 2 s`)**:
  * `test_normal_489795e0` & `test_normal_62c57027`: **`0` false alarms** each.
  * `test_high_traffic_4c59179a` & `test_high_traffic_c8ab59df`: **`0` false alarms** each.
  * `test_delay_fault_4a475966` & `test_delay_fault_b5ccc077`: `0` pre-onset alarms, detected **`+2 s`** after `fault_onset_s = 14 s` in **both** fault runs, and `1` recovery-boundary alarm each (`2` FPs total).

### Next-Interval Forecasting (Healthy Test Runs)
| Metric | Model | Selected | Test MAE | Test RMSE | 90% PI Coverage |
|---|---|---|---:|---:|---:|
| **`latency_mean_ms`** | **GRU Forecaster** | **Yes** | **16.339** | **21.029** | **0.8906** |
| **`latency_mean_ms`** | Persistence | No | 19.070 | 25.427 | `N/A` |
| **`request_count`** | **Persistence** | **Yes** | **0.062** | **0.306** | `N/A` |
| **`request_count`** | GRU Forecaster | No | 0.652 | 0.744 | 0.8906 |

### CPU Inference Latency (`batch_size = 1`)
* **GRU Forecaster**: `p50 = 0.5335 ms`, `p95 = 0.6969 ms` per sequence.
* **Compact Isolation Forest (`3d`, `sklearn`, `n_estimators=200`)**: `p50 = 29.2692 ms`, `p95 = 42.4571 ms` per single-row `score_samples` call (due to scikit-learn per-call dispatch overhead at batch size 1; batch scoring or smaller tree count should be benchmarked before production serving).
