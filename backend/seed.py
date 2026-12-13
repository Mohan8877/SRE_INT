import json
import os
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from argon2 import PasswordHasher

with psycopg.connect(
    host="db", dbname="sre", user="postgres", password=os.environ["PG_ADMIN"]
) as db:
    for role, secret in [("sre_reader", "PG_READER"), ("sre_writer", "PG_WRITER")]:
        if not db.execute(
            "SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)
        ).fetchone():
            db.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(os.environ[secret])
                )
            )
    db.execute(Path("backend/schema.sql").read_text())
    for tenant in ["A", "B"]:
        email = f"operator-{tenant.lower()}@sre.local"
        if db.execute("SELECT 1 FROM accounts WHERE email=%s", (email,)).fetchone():
            continue
        org, project, service, integration, actor, environment = [
            uuid4() for _ in range(6)
        ]
        db.execute(
            "INSERT INTO organizations VALUES (%s,%s)", (org, f"Organization {tenant}")
        )
        db.execute("INSERT INTO projects(org,id,name) VALUES (%s,%s,%s)", (org, project, f"Org {tenant} Primary"))
        db.execute(
            "INSERT INTO services VALUES (%s,%s,%s,'checkout')", (org, project, service)
        )
        db.execute(
            "INSERT INTO accounts VALUES (%s,%s,%s)",
            (actor, email, PasswordHasher().hash(os.environ[tenant + "_PASSWORD"])),
        )
        db.execute("INSERT INTO memberships(actor,org,role) VALUES (%s,%s,'org_admin')", (actor, org))
        db.execute(
            "INSERT INTO grants VALUES (%s,%s,%s,%s)", (actor, org, project, service)
        )
        db.execute(
            "INSERT INTO integrations VALUES (%s,%s,%s,%s,%s)",
            (integration, org, project, service, environment),
        )
        db.execute(
            "INSERT INTO keys(digest,integration) VALUES (%s,%s)",
            (sha256(os.environ[tenant + "_KEY"].encode()).hexdigest(), integration),
        )
        db.execute(
            "INSERT INTO telemetry_quotas(org,project) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (org, project),
        )

    # Seed Phase 3 HDFS log sequence transformer model registry entry (shadow mode)
    reg_id = UUID("10000000-0000-4000-8000-000000000001")
    ver_id = UUID("20000000-0000-4000-8000-000000000001")
    db.execute(
        """INSERT INTO model_registry(id,name,task,description)
        VALUES (%s,%s,%s,%s) ON CONFLICT (name) DO NOTHING""",
        (
            reg_id,
            "hdfs-log-sequence-transformer",
            "log_sequence_anomaly",
            "Causal next-template Transformer trained on LogHub HDFS_v1 normal training blocks.",
        ),
    )
    db.execute(
        """INSERT INTO model_versions(
            id,registry_id,model_name,version,artifact_uri,
            artifact_sha256,bundle_sha256,report_sha256,
            framework,scoring_method,threshold,comparison,metrics,provenance,status
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s)
        ON CONFLICT (model_name,version) DO UPDATE
        SET artifact_sha256=EXCLUDED.artifact_sha256
        WHERE model_versions.artifact_sha256='481034aca47e81b661d21146ad9a1618db6a39093b68bc856980d64892024c98'""",
        (
            ver_id,
            reg_id,
            "hdfs-log-sequence-transformer",
            "1.0.0",
            "local://.local/hdfs/transformer_val.pt",
            "481034aca47e81b3c73bdfb40e1e411f63d880c99df92274debbff1d310f2c74",
            "7f4fbca50fa0d0fae5f2d9d440d50224678e3f7463a476a1faab31cb62786e6e",
            "aa110590f6b041b661d21146ad9a1618db6a39093b68bc856980d64892024c98",
            "pytorch+drain3",
            "len_norm",
            6.787371943987393,
            ">=",
            json.dumps(
                {
                    "validation": {"pr_auc": 0.99744, "f1": 0.990807, "cpu_p95_ms": 2.0649},
                    "test": {"pr_auc": 0.990747, "f1": 0.939241, "precision": 0.88756, "recall": 0.997312, "tp": 1113, "fp": 141, "fn": 3, "tn": 85011},
                }
            ),
            json.dumps(
                {
                    "run_id": None,
                    "status": "unverified_run_id",
                    "note": "Kaggle bundle, checkpoint, and test_report threshold/parity verified; Kaggle run_id not embedded in bundle.",
                    "formula": "max(pos_nlls) - log(max(1, N))",
                    "definition_of_N": "Number of log events in sequence",
                }
            ),
            "SHADOW_UNVERIFIED_RUN_ID",
        ),
    )

    # Seed Phase 4 Compact Isolation Forest (3d) model registry entry
    m_reg_id = UUID("10000000-0000-4000-8000-000000000002")
    m_ver_id = UUID("20000000-0000-4000-8000-000000000002")
    db.execute(
        """INSERT INTO model_registry(id,name,task,description)
        VALUES (%s,%s,%s,%s) ON CONFLICT (name) DO NOTHING""",
        (
            m_reg_id,
            "orders-api-metric-isolation-forest",
            "metric_anomaly_detection",
            "Compact 3-feature Isolation Forest (request_count, latency_mean_ms, latency_p95_ms) for orders-api 2s intervals.",
        ),
    )
    db.execute(
        """INSERT INTO model_versions(
            id,registry_id,model_name,version,artifact_uri,
            artifact_sha256,bundle_sha256,report_sha256,
            framework,scoring_method,threshold,comparison,metrics,provenance,status
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s)
        ON CONFLICT (model_name,version) DO NOTHING""",
        (
            m_ver_id,
            m_reg_id,
            "orders-api-metric-isolation-forest",
            "1.0.0",
            "local://.local/metrics_phase4_v2/phase4_bundle.pkl",
            "b53b15c11c071fc84b63c946c4da1a67deae558925b90b2f29a5aaa2bb719733",
            "b53b15c11c071fc84b63c946c4da1a67deae558925b90b2f29a5aaa2bb719733",
            "03b2241625369fa30749f1b171e998d73b789daa2b6afa41d029515051a6667b",
            "scikit-learn",
            "neg_score_samples",
            0.7051194724881082,
            ">=",
            json.dumps(
                {
                    "validation": {"pr_auc": 0.8874, "f1": 0.9032, "precision": 0.9333, "recall": 0.875},
                    "test_full": {"pr_auc": 0.8079, "f1": 0.7143, "precision": 0.8333, "recall": 0.625, "tp": 10, "fp": 2, "fn": 6, "tn": 108},
                }
            ),
            json.dumps(
                {
                    "dataset": "metrics_phase4_v2",
                    "features": ["request_count", "latency_mean_ms", "latency_p95_ms"],
                    "interval_seconds": 2,
                    "n_estimators": 200,
                    "seed": 2026,
                }
            ),
            "SHADOW_VERIFIED",
        ),
    )

    # Seed Phase 4 GRU Forecaster model registry entry
    f_reg_id = UUID("10000000-0000-4000-8000-000000000003")
    f_ver_id = UUID("20000000-0000-4000-8000-000000000003")
    db.execute(
        """INSERT INTO model_registry(id,name,task,description)
        VALUES (%s,%s,%s,%s) ON CONFLICT (name) DO NOTHING""",
        (
            f_reg_id,
            "orders-api-metric-gru-forecaster",
            "metric_forecasting",
            "GRU next-interval latency_mean_ms forecaster with empirical 90% PI + persistence request_count for orders-api 2s buckets.",
        ),
    )
    db.execute(
        """INSERT INTO model_versions(
            id,registry_id,model_name,version,artifact_uri,
            artifact_sha256,bundle_sha256,report_sha256,
            framework,scoring_method,threshold,comparison,metrics,provenance,status
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s)
        ON CONFLICT (model_name,version) DO NOTHING""",
        (
            f_ver_id,
            f_reg_id,
            "orders-api-metric-gru-forecaster",
            "1.0.0",
            "local://.local/metrics_phase4_v2/gru_forecaster.pt",
            "ef34a2908e39ac0df273ecdcae9f938d263c7a596e52c674474eaf5eba303aad",
            "b53b15c11c071fc84b63c946c4da1a67deae558925b90b2f29a5aaa2bb719733",
            "03b2241625369fa30749f1b171e998d73b789daa2b6afa41d029515051a6667b",
            "pytorch+sklearn",
            "gru_next_bucket_pi90_and_persistence",
            0.0,
            "none",
            json.dumps(
                {
                    "test_latency_mean_ms": {"gru_mae": 18.817, "gru_rmse": 23.028, "pi90_coverage": 0.8906},
                    "test_request_count": {"persistence_mae": 0.083, "persistence_rmse": 0.289},
                }
            ),
            json.dumps(
                {
                    "dataset": "metrics_phase4_v2",
                    "features": ["request_count", "latency_mean_ms", "latency_p95_ms"],
                    "window_size": 5,
                    "interval_seconds": 2,
                    "seed": 2026,
                }
            ),
            "SHADOW_VERIFIED",
        ),
    )
