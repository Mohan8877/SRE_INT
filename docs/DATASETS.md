# Dataset acquisition and licensing plan

[Phase 0 blueprint](BLUEPRINT.md)

## First candidate

Use LogHub HDFS_v1 full raw logs and block anomaly labels. Verify archive identity and label file before ingestion. The catalog distinguishes v1 from other HDFS collections and describes research/academic use. It also warns that some source logs retain original identifiers. Distribution and commercial model use require a separate determination. [LogHub catalog and terms](https://github.com/logpai/loghub)

## Acquisition gates

| Acquisition gate | Evidence required | If unresolved |
|---|---|---|
| Intended use | Owner identifies internal research, publication, redistribution, hosted inference and checkpoint distribution separately. Record reviewer, date, original provider, exact download URL/release and archive terms. | Hold the affected use. |
| Rights | Read repository license, upstream provider conditions, archive metadata, attribution and citation instructions. Record permissions separately for raw records, labels, transformed templates, published examples and trained weights. Seek written clarification for conflicts. | Run a controlled Demo experiment using project-owned recordings once their provenance is documented. |
| Integrity | Pin archive and label checksums, byte sizes, acquisition time and retrieval instructions. Quarantine malformed files. Keep a private immutable copy under restricted access. | Investigate mismatches before training. |
| Privacy | Inspect samples in restricted storage, mask hosts, IPs and identifiers before feature extraction, retain internal block keys only for grouping. Audit access and deletion dates. | Restrict affected material and regenerate sanitized inputs. |
| Reproducibility | Manifest names source, citations, label mapping, redaction/parser revisions, exclusions, class counts, split boundaries and checksums. Store manifests and approved aggregate reports with the run. | Mark the run ineligible for comparison. |

## Later datasets and controlled experiments

Subsequent research may use BGL for classification, OpenStack for operational patterns, Thunderbird for scale and LogHub-2.0 for parsing. Qualify each independently. Collect Demo and owned FastAPI telemetry in separate runs with fault onset, end, affected service, severity and recovery recorded. Hold out whole runs. Keep research domains separate in reports. External tenant telemetry requires explicit consent, scope, retention and revocation arrangements before training.

## HDFS_v1 research-use decision · 3 December 2026

This run uses the HDFS_v1 archive from LogHub collection v8, DOI 10.5281/zenodo.8196385. Xu and colleagues collected the benchmark workload. Its ground truth is a rule-derived normal/anomalous label for a whole HDFS block. Cite Xu et al., *Detecting Large-Scale System Problems by Mining Console Logs* (SOSP 2009), and Zhu et al., *Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics* (ISSRE 2023). [HDFS provenance and citations](https://github.com/logpai/loghub/tree/dd61d0952749ee7963bde24220d1be5ede023033/HDFS) · [LogHub](https://github.com/logpai/loghub)

The Zenodo rights field lists CC BY 4.0. Its description and the repository license specify research or academic use, require attribution to LogHub and require the notice to accompany copies. Private offline evaluation fits the stated research use. Commercial use, redistribution of records or labels, and distribution of derived templates or weights remain uncleared for this project. Store the archive, upstream notice and fitted artifacts together in private local storage. Only code, synthetic tests and aggregate measurements belong in the repository. [Archive and deposit terms](https://zenodo.org/records/8196385) · [Versioned LogHub license](https://github.com/logpai/loghub/blob/dd61d0952749ee7963bde24220d1be5ede023033/LICENSE)
