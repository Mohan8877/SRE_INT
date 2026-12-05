CREATE TABLE IF NOT EXISTS organizations (id uuid PRIMARY KEY, name text NOT NULL);
CREATE TABLE IF NOT EXISTS projects (org uuid REFERENCES organizations, id uuid NOT NULL, name text NOT NULL DEFAULT 'Default Project', PRIMARY KEY(org,id));
ALTER TABLE projects ADD COLUMN IF NOT EXISTS name text NOT NULL DEFAULT 'Default Project';
CREATE TABLE IF NOT EXISTS services (org uuid, project uuid, id uuid UNIQUE NOT NULL, name text NOT NULL,
 PRIMARY KEY(org,project,id), FOREIGN KEY(org,project) REFERENCES projects);
CREATE TABLE IF NOT EXISTS accounts (id uuid PRIMARY KEY, email text UNIQUE NOT NULL, password_hash text NOT NULL);
CREATE TABLE IF NOT EXISTS memberships (actor uuid REFERENCES accounts, org uuid REFERENCES organizations, role text NOT NULL DEFAULT 'org_admin', PRIMARY KEY(actor,org));
ALTER TABLE memberships ADD COLUMN IF NOT EXISTS role text NOT NULL DEFAULT 'org_admin';
CREATE TABLE IF NOT EXISTS grants (actor uuid, org uuid, project uuid, service uuid,
 PRIMARY KEY(actor,org,project,service), FOREIGN KEY(actor,org) REFERENCES memberships,
 FOREIGN KEY(org,project,service) REFERENCES services);
CREATE TABLE IF NOT EXISTS integrations (id uuid UNIQUE NOT NULL, org uuid, project uuid, service uuid, environment uuid NOT NULL,
 PRIMARY KEY(org,project,service,id), FOREIGN KEY(org,project,service) REFERENCES services);
CREATE TABLE IF NOT EXISTS keys (digest text PRIMARY KEY, integration uuid REFERENCES integrations(id), revoked boolean DEFAULT false,
 expires_at timestamptz NOT NULL DEFAULT now() + interval '30 days');
CREATE TABLE IF NOT EXISTS sessions (digest text PRIMARY KEY, actor uuid REFERENCES accounts, expiry timestamptz NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid());
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS id uuid NOT NULL DEFAULT gen_random_uuid();
CREATE TABLE IF NOT EXISTS password_reset_tokens (
 digest text PRIMARY KEY,
 actor uuid NOT NULL REFERENCES accounts(id),
 expires_at timestamptz NOT NULL,
 used_at timestamptz
);
CREATE TABLE IF NOT EXISTS log_events (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org uuid NOT NULL, project uuid NOT NULL,
 service uuid NOT NULL, integration uuid NOT NULL, source_event_id uuid NOT NULL, event_ns bigint NOT NULL,
 body text NOT NULL, severity text NOT NULL, trace_id text NOT NULL,
 FOREIGN KEY(org,project,service,integration) REFERENCES integrations,
 UNIQUE(org,project,integration,source_event_id));
CREATE INDEX IF NOT EXISTS logs_service_time ON log_events(org,project,service,event_ns DESC,id DESC);
CREATE TABLE IF NOT EXISTS conflicts (org uuid, project uuid, integration uuid, source_event_id uuid, fingerprint text,
 PRIMARY KEY(org,project,integration,source_event_id,fingerprint));
ALTER TABLE log_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE log_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_events ON log_events;
CREATE POLICY scoped_events ON log_events USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);
GRANT SELECT ON accounts,organizations,grants,services,integrations,keys,log_events TO sre_reader;
GRANT SELECT,INSERT ON organizations TO sre_reader;
GRANT SELECT,INSERT,DELETE ON sessions TO sre_reader;
GRANT SELECT,INSERT,UPDATE ON password_reset_tokens TO sre_reader;
GRANT SELECT,INSERT ON log_events TO sre_writer;
GRANT INSERT ON conflicts TO sre_writer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO sre_writer;

-- Phase 2: Multi-signal telemetry (metrics, traces/spans, deployments, dependencies, quotas, heartbeats)

CREATE TABLE IF NOT EXISTS metric_samples (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 integration uuid NOT NULL,
 source_event_id uuid NOT NULL,
 event_ns bigint NOT NULL,
 metric_name text NOT NULL,
 metric_type text NOT NULL DEFAULT 'gauge',
 unit text NOT NULL DEFAULT '',
 value_double double precision NOT NULL,
 attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
 FOREIGN KEY(org,project,service,integration) REFERENCES integrations,
 UNIQUE(org,project,integration,source_event_id)
);
CREATE INDEX IF NOT EXISTS metrics_service_time ON metric_samples(org,project,service,metric_name,event_ns DESC,id DESC);

CREATE TABLE IF NOT EXISTS spans (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 integration uuid NOT NULL,
 source_event_id uuid NOT NULL,
 trace_id text NOT NULL,
 span_id text NOT NULL,
 parent_span_id text NOT NULL DEFAULT '',
 name text NOT NULL,
 kind text NOT NULL DEFAULT 'INTERNAL',
 status_code text NOT NULL DEFAULT 'UNSET',
 start_ns bigint NOT NULL,
 end_ns bigint NOT NULL,
 duration_ns bigint NOT NULL,
 attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
 FOREIGN KEY(org,project,service,integration) REFERENCES integrations,
 UNIQUE(org,project,integration,source_event_id)
);
CREATE INDEX IF NOT EXISTS spans_service_time ON spans(org,project,service,start_ns DESC,id DESC);
CREATE INDEX IF NOT EXISTS spans_trace_lookup ON spans(org,project,trace_id,start_ns ASC);

CREATE TABLE IF NOT EXISTS deployment_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 integration uuid NOT NULL,
 source_event_id uuid NOT NULL,
 event_ns bigint NOT NULL,
 version text NOT NULL,
 environment_name text NOT NULL DEFAULT 'production',
 commit_sha text NOT NULL DEFAULT '',
 deployed_by text NOT NULL DEFAULT '',
 metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
 FOREIGN KEY(org,project,service,integration) REFERENCES integrations,
 UNIQUE(org,project,integration,source_event_id)
);
CREATE INDEX IF NOT EXISTS deployments_service_time ON deployment_events(org,project,service,event_ns DESC,id DESC);

CREATE TABLE IF NOT EXISTS service_dependencies (
 org uuid NOT NULL,
 project uuid NOT NULL,
 source_service uuid NOT NULL,
 target_service uuid NOT NULL,
 call_count bigint NOT NULL DEFAULT 1,
 last_seen_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(org,project,source_service,target_service),
 FOREIGN KEY(org,project,source_service) REFERENCES services(org,project,id),
 FOREIGN KEY(org,project,target_service) REFERENCES services(org,project,id)
);

CREATE TABLE IF NOT EXISTS telemetry_quotas (
 org uuid NOT NULL,
 project uuid NOT NULL,
 max_events_per_minute integer NOT NULL DEFAULT 6000,
 max_queue_depth integer NOT NULL DEFAULT 10000,
 PRIMARY KEY(org,project),
 FOREIGN KEY(org,project) REFERENCES projects
);

CREATE TABLE IF NOT EXISTS integration_heartbeats (
 integration uuid PRIMARY KEY REFERENCES integrations(id),
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 last_seen_at timestamptz NOT NULL DEFAULT now(),
 last_signal_type text NOT NULL DEFAULT 'logs',
 events_accepted bigint NOT NULL DEFAULT 0,
 FOREIGN KEY(org,project,service,integration) REFERENCES integrations
);

ALTER TABLE metric_samples ENABLE ROW LEVEL SECURITY;
ALTER TABLE metric_samples FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_metrics ON metric_samples;
CREATE POLICY scoped_metrics ON metric_samples USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

ALTER TABLE spans ENABLE ROW LEVEL SECURITY;
ALTER TABLE spans FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_spans ON spans;
CREATE POLICY scoped_spans ON spans USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

ALTER TABLE deployment_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE deployment_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_deployments ON deployment_events;
CREATE POLICY scoped_deployments ON deployment_events USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

ALTER TABLE service_dependencies ENABLE ROW LEVEL SECURITY;
ALTER TABLE service_dependencies FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_dependencies ON service_dependencies;
CREATE POLICY scoped_dependencies ON service_dependencies USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid);

GRANT SELECT ON metric_samples,spans,deployment_events,service_dependencies,telemetry_quotas,integration_heartbeats,memberships,projects TO sre_reader;
GRANT SELECT,INSERT ON accounts,services,grants,integrations,keys TO sre_reader;
GRANT SELECT,INSERT,DELETE ON accounts TO sre_reader;
REVOKE UPDATE ON accounts FROM sre_reader;
GRANT UPDATE (password_hash) ON accounts TO sre_reader;
GRANT SELECT,INSERT,UPDATE,DELETE ON projects,keys,telemetry_quotas,services,integrations,memberships,grants,password_reset_tokens TO sre_reader;
GRANT SELECT,INSERT,DELETE ON organizations TO sre_reader;
GRANT SELECT,INSERT ON metric_samples,spans,deployment_events TO sre_writer;
GRANT SELECT,INSERT,UPDATE ON service_dependencies,integration_heartbeats TO sre_writer;
GRANT SELECT ON services,integrations,projects TO sre_writer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO sre_writer;

-- Phase 3 (Issue 3.3): Model registry and shadow-mode log anomaly scoring

CREATE TABLE IF NOT EXISTS model_registry (
 id uuid PRIMARY KEY,
 name text UNIQUE NOT NULL,
 task text NOT NULL,
 description text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS model_versions (
 id uuid PRIMARY KEY,
 registry_id uuid NOT NULL REFERENCES model_registry(id),
 model_name text NOT NULL,
 version text NOT NULL,
 artifact_uri text NOT NULL,
 artifact_sha256 text NOT NULL,
 bundle_sha256 text NOT NULL,
 report_sha256 text NOT NULL,
 framework text NOT NULL,
 scoring_method text NOT NULL,
 threshold double precision NOT NULL,
 comparison text NOT NULL DEFAULT '>=',
 metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
 provenance jsonb NOT NULL DEFAULT '{}'::jsonb,
 status text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(model_name, version)
);

CREATE TABLE IF NOT EXISTS log_anomaly_scores (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 integration uuid NOT NULL,
 model_version_id uuid NOT NULL REFERENCES model_versions(id),
 sequence_key text NOT NULL,
 source_event_id uuid NOT NULL,
 event_ns bigint NOT NULL,
 event_count integer NOT NULL,
 unknown_count integer NOT NULL,
 template_coverage double precision NOT NULL,
 anomaly_score double precision,
 threshold double precision NOT NULL,
 predicted_anomaly boolean NOT NULL DEFAULT false,
 scoring_status text NOT NULL,
 shadow_mode boolean NOT NULL DEFAULT true,
 evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
 scored_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(org,project,service,integration) REFERENCES integrations,
 UNIQUE(org,project,service,model_version_id,sequence_key,source_event_id)
);
CREATE INDEX IF NOT EXISTS log_anomalies_service_time ON log_anomaly_scores(org,project,service,event_ns DESC,id DESC);

ALTER TABLE log_anomaly_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE log_anomaly_scores FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_log_anomalies ON log_anomaly_scores;
CREATE POLICY scoped_log_anomalies ON log_anomaly_scores USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

GRANT SELECT ON model_registry,model_versions,log_anomaly_scores TO sre_reader;
GRANT SELECT ON model_registry,model_versions,log_events TO sre_writer;
GRANT SELECT,INSERT ON log_anomaly_scores TO sre_writer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO sre_writer;

-- Phase 5: Metric anomaly shadow scores, shadow incidents, evidence, and RCA hypotheses

CREATE TABLE IF NOT EXISTS metric_anomaly_scores (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 integration uuid NOT NULL,
 environment uuid NOT NULL,
 model_version_id uuid NOT NULL REFERENCES model_versions(id),
 event_ns bigint NOT NULL,
 request_count double precision NOT NULL,
 latency_mean_ms double precision NOT NULL,
 latency_p95_ms double precision NOT NULL,
 anomaly_score double precision NOT NULL,
 threshold double precision NOT NULL,
 predicted_anomaly boolean NOT NULL,
 shadow_mode boolean NOT NULL DEFAULT true,
 source_metric_ids jsonb NOT NULL DEFAULT '{}'::jsonb,
 scored_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(org,project,service,integration) REFERENCES integrations,
 UNIQUE(org,project,service,environment,model_version_id,event_ns)
);
ALTER TABLE metric_anomaly_scores ADD COLUMN IF NOT EXISTS environment uuid;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'metric_anomaly_scores_org_project_service_model_version_id__key') THEN
    ALTER TABLE metric_anomaly_scores DROP CONSTRAINT metric_anomaly_scores_org_project_service_model_version_id__key;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'metric_anomaly_scores_env_unique') THEN
    ALTER TABLE metric_anomaly_scores ADD CONSTRAINT metric_anomaly_scores_env_unique UNIQUE(org,project,service,environment,model_version_id,event_ns);
  END IF;
END $$;
CREATE INDEX IF NOT EXISTS metric_anomalies_service_time ON metric_anomaly_scores(org,project,service,event_ns DESC,id DESC);

CREATE TABLE IF NOT EXISTS incidents (
 id uuid PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 environment uuid NOT NULL,
 title text NOT NULL,
 severity text NOT NULL DEFAULT 'medium',
 status text NOT NULL DEFAULT 'open',
 shadow_mode boolean NOT NULL DEFAULT true,
 healthy_streak integer NOT NULL DEFAULT 0,
 first_seen_ns bigint NOT NULL,
 last_seen_ns bigint NOT NULL,
 resolved_ns bigint,
 created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(org,project,service) REFERENCES services(org,project,id)
);
CREATE INDEX IF NOT EXISTS incidents_service_status ON incidents(org,project,service,status,first_seen_ns DESC);

CREATE TABLE IF NOT EXISTS incident_evidence (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 incident_id uuid NOT NULL REFERENCES incidents(id),
 signal_type text NOT NULL,
 source_event_id uuid NOT NULL,
 event_ns bigint NOT NULL,
 summary text NOT NULL,
 metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
 UNIQUE(incident_id,signal_type,source_event_id)
);
CREATE INDEX IF NOT EXISTS incident_evidence_lookup ON incident_evidence(incident_id,event_ns ASC);

CREATE TABLE IF NOT EXISTS root_cause_hypotheses (
 id uuid PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 incident_id uuid NOT NULL REFERENCES incidents(id),
 rank integer NOT NULL,
 hypothesis_key text NOT NULL,
 title text NOT NULL,
 confidence_score double precision NOT NULL,
 supporting_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
 uncertainties jsonb NOT NULL DEFAULT '[]'::jsonb,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(incident_id,hypothesis_key)
);

ALTER TABLE metric_anomaly_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE metric_anomaly_scores FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_metric_anomalies ON metric_anomaly_scores;
CREATE POLICY scoped_metric_anomalies ON metric_anomaly_scores USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

ALTER TABLE incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE incidents FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_incidents ON incidents;
CREATE POLICY scoped_incidents ON incidents USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

ALTER TABLE incident_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE incident_evidence FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_incident_evidence ON incident_evidence;
CREATE POLICY scoped_incident_evidence ON incident_evidence USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

ALTER TABLE root_cause_hypotheses ENABLE ROW LEVEL SECURITY;
ALTER TABLE root_cause_hypotheses FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_rca ON root_cause_hypotheses;
CREATE POLICY scoped_rca ON root_cause_hypotheses USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

GRANT SELECT ON metric_anomaly_scores,incidents,incident_evidence,root_cause_hypotheses TO sre_reader;
GRANT SELECT,INSERT,UPDATE ON incidents,root_cause_hypotheses TO sre_reader;
GRANT SELECT,INSERT ON metric_anomaly_scores,incident_evidence TO sre_writer;
GRANT SELECT,INSERT,UPDATE ON incidents,root_cause_hypotheses TO sre_writer;
GRANT SELECT ON log_anomaly_scores,metric_samples,spans,deployment_events,service_dependencies TO sre_writer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO sre_writer;

-- Phase 6: Live metric forecasts (GRU latency_mean_ms + 90% PI + persistence request_count)

CREATE TABLE IF NOT EXISTS metric_forecasts (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 integration uuid NOT NULL,
 environment uuid NOT NULL,
 model_version_id uuid NOT NULL REFERENCES model_versions(id),
 artifact_version text NOT NULL,
 last_input_bucket_ns bigint NOT NULL,
 target_bucket_ns bigint NOT NULL,
 issued_at timestamptz NOT NULL DEFAULT now(),
 status text NOT NULL DEFAULT 'pending',
 forecast_latency_mean_ms double precision NOT NULL,
 pi90_lower_ms double precision NOT NULL,
 pi90_upper_ms double precision NOT NULL,
 forecast_request_count double precision NOT NULL,
 actual_latency_mean_ms double precision,
 actual_request_count double precision,
 observed_at timestamptz,
 source_bucket_ns jsonb NOT NULL DEFAULT '[]'::jsonb,
 source_metric_ids jsonb NOT NULL DEFAULT '{}'::jsonb,
 FOREIGN KEY(org,project,service,integration) REFERENCES integrations,
 UNIQUE(org,project,service,environment,model_version_id,target_bucket_ns)
);
CREATE INDEX IF NOT EXISTS metric_forecasts_lookup ON metric_forecasts(org,project,service,environment,target_bucket_ns DESC,id DESC);

ALTER TABLE metric_forecasts ENABLE ROW LEVEL SECURITY;
ALTER TABLE metric_forecasts FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_metric_forecasts ON metric_forecasts;
CREATE POLICY scoped_metric_forecasts ON metric_forecasts USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

GRANT SELECT ON metric_forecasts TO sre_reader;
GRANT SELECT,INSERT,UPDATE ON metric_forecasts TO sre_writer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO sre_writer;

-- Phase 6 Issue 6.2: Incident operator feedback and immutable archived reports

CREATE TABLE IF NOT EXISTS incident_feedback (
 id uuid PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 incident_id uuid NOT NULL REFERENCES incidents(id),
 actor uuid NOT NULL REFERENCES accounts(id),
 author_email text NOT NULL,
 category text NOT NULL,
 note text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS incident_feedback_lookup ON incident_feedback(incident_id,created_at ASC);

ALTER TABLE incident_feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE incident_feedback FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_incident_feedback ON incident_feedback;
CREATE POLICY scoped_incident_feedback ON incident_feedback USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

CREATE TABLE IF NOT EXISTS incident_reports (
 id uuid PRIMARY KEY,
 org uuid NOT NULL,
 project uuid NOT NULL,
 service uuid NOT NULL,
 incident_id uuid NOT NULL REFERENCES incidents(id),
 version integer NOT NULL,
 created_by uuid NOT NULL REFERENCES accounts(id),
 author_email text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 snapshot jsonb NOT NULL,
 UNIQUE(incident_id,version)
);
CREATE INDEX IF NOT EXISTS incident_reports_lookup ON incident_reports(incident_id,version DESC);

ALTER TABLE incident_reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE incident_reports FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_incident_reports ON incident_reports;
CREATE POLICY scoped_incident_reports ON incident_reports USING
 (org=nullif(current_setting('sre.org',true),'')::uuid AND project=nullif(current_setting('sre.project',true),'')::uuid
 AND service=nullif(current_setting('sre.service',true),'')::uuid);

GRANT SELECT,INSERT,DELETE ON incident_feedback,incident_reports TO sre_reader;
GRANT DELETE ON log_events,metric_samples,spans,deployment_events,service_dependencies,integration_heartbeats,log_anomaly_scores,metric_anomaly_scores,metric_forecasts,incident_evidence,incidents,root_cause_hypotheses TO sre_reader;
