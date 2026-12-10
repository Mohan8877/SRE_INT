export type Route = "/" | "/login" | "/signup" | "/home";

export type Service = {
  org: string;
  project: string;
  project_name?: string;
  service: string;
  name: string;
  organization: string;
  role?: string;
};

export type MeInfo = {
  actor: string;
  email: string;
  memberships: { org: string; organization: string; role: string }[];
  projects: { org: string; organization: string; project: string; name: string; role: string }[];
};

export type ProjectSettings = {
  org: string;
  organization: string;
  project: string;
  name: string;
  role: string;
  max_events_per_minute: number;
  max_queue_depth: number;
  services: { service: string; name: string }[];
  integrations: { integration: string; service: string; service_name: string; environment: string; active_keys: number }[];
};

export type OrgMember = { actor: string; email: string; role: string };

export type Log = {
  source_event_id: string;
  time_unix_nano: string;
  body: string;
  severity: string;
  trace_id: string;
};

export type Metric = {
  source_event_id: string;
  time_unix_nano: string;
  metric_name: string;
  metric_type: string;
  unit: string;
  value: number;
};

export type Span = {
  source_event_id: string;
  trace_id: string;
  span_id: string;
  parent_span_id: string;
  name: string;
  kind: string;
  status_code: string;
  start_ns: string;
  duration_ns: string;
};

export type Deployment = {
  source_event_id: string;
  time_unix_nano: string;
  version: string;
  environment_name: string;
  commit_sha: string;
  deployed_by: string;
};

export type Health = {
  status: string;
  counts: {
    logs: number;
    error_logs: number;
    metrics: number;
    spans: number;
    error_spans: number;
    deployments: number;
  };
  quota: { max_events_per_minute: number; current_minute_events: number; max_queue_depth: number };
  backlog: { logs: number; metrics: number; traces: number; deployments: number };
  integrations: {
    integration: string;
    last_seen_at: string;
    last_signal_type: string;
    events_accepted: number;
    connected: boolean;
  }[];
};

export type Tab = "home" | "logs" | "metrics" | "forecasts" | "traces" | "deployments" | "health" | "external" | "incidents" | "settings" | "about";

export type ExternalData = {
  service: string;
  name: string;
  organization: string;
  total_events: number;
  events_per_minute: number;
  by_type: { type: string; count: number }[];
  by_domain: { domain: string; count: number }[];
  activity_trend: { bucket_utc: string; count: number }[];
  github_health: {
    provider: string;
    indicator: string;
    description: string;
    updated_at: string;
    components: { id: string; name: string; status: string; updated_at: string }[];
  } | null;
  external_incidents: {
    incident_id: string;
    provider: string;
    origin: string;
    name: string;
    status: string;
    impact: string;
    created_at: string;
    updated_at: string;
    resolved_at: string | null;
    update_body: string;
  }[];
  sync: {
    status: string;
    last_seen_at: string | null;
    events_accepted: number;
    last_signal_type: string | null;
  };
  ml_compatibility: {
    status: string;
    message: string;
  };
};

export type Forecast = {
  id: number;
  service: string;
  environment: string;
  artifact_version: string;
  last_input_bucket_ns: string;
  target_bucket_ns: string;
  issued_at: string;
  status: string;
  forecast_latency_mean_ms: number;
  pi90_lower_ms: number;
  pi90_upper_ms: number;
  forecast_request_count: number;
  actual_latency_mean_ms: number | null;
  actual_request_count: number | null;
  observed_at: string | null;
};

export type ForecastReadiness = {
  environment: string;
  state: string;
  consecutive_buckets: number;
  required_buckets: number;
  last_bucket_ns: string | null;
  message: string;
};

export type IncidentSummary = {
  id: string;
  org: string;
  project: string;
  service: string;
  environment: string;
  title: string;
  severity: string;
  status: string;
  shadow_mode: boolean;
  healthy_streak: number;
  first_seen_ns: string;
  last_seen_ns: string;
  resolved_ns: string | null;
};

export type Hypothesis = {
  rank: number;
  hypothesis_key: string;
  title: string;
  confidence_score: number;
  supporting_evidence: string[];
  uncertainties: string[];
};

export type IncidentDetail = {
  id: string;
  service: string;
  environment: string;
  title: string;
  severity: string;
  status: string;
  shadow_mode: boolean;
  healthy_streak: number;
  first_seen_ns: string;
  last_seen_ns: string;
  resolved_ns: string | null;
  evidence_count: number;
  hypotheses: Hypothesis[];
};

export type TimelineEvent = {
  time_unix_nano: string;
  signal: string;
  source_ids: Record<string, any>;
  detail: Record<string, any>;
};

export type IncidentTimeline = {
  incident_id: string;
  timeline: TimelineEvent[];
  dependencies: { source_name: string; target_name: string; call_count: number }[];
  log_intelligence_status: { scoring_status: string; cnt: number }[];
};

export type IncidentFeedback = {
  id: string;
  incident_id: string;
  actor: string;
  author_email: string;
  category: string;
  note: string;
  created_at: string;
};

export type ArchivedReportSummary = {
  id: string;
  incident_id: string;
  version: number;
  created_by: string;
  author_email: string;
  created_at: string;
};

export type ArchivedReport = ArchivedReportSummary & {
  service: string;
  snapshot: {
    incident: Record<string, any>;
    triggering_score: Record<string, any> | null;
    supporting_evidence_ids: { signal_type: string; source_event_id: string; event_ns: string; summary: string }[];
    hypotheses: Hypothesis[];
    recovery_evidence: TimelineEvent[];
    operator_feedback: IncidentFeedback[];
    timeline: TimelineEvent[];
  };
};

export function fmtNs(ns: string) {
  return new Date(Number(BigInt(ns) / 1000000n)).toISOString();
}

export async function json(path: string, options: RequestInit = {}) {
  let r: Response;
  try {
    r = await fetch(path, { cache: "no-store", ...options });
  } catch (err) {
    if ((err as Error)?.name === "AbortError") throw err;
    throw new Error("Backend unavailable: could not reach the server.");
  }
  if (!r.ok) {
    if (r.status === 401) throw new Error("Sign in with a valid account.");
    if (r.status === 403) throw new Error("Access denied: you do not have permission for this resource.");
    if (r.status === 404) throw new Error("Not found: the requested resource does not exist in this scope.");
    if (r.status === 502 || r.status === 503 || r.status === 504) {
      throw new Error("Backend unavailable: the server could not complete this request.");
    }
    throw new Error(`Could not load the requested data (HTTP ${r.status}).`);
  }
  return r.json();
}
