import React, { FormEvent, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

type Service = { service: string; name: string; organization: string };
type Log = { source_event_id: string; time_unix_nano: string; body: string; severity: string; trace_id: string };
type Metric = { source_event_id: string; time_unix_nano: string; metric_name: string; metric_type: string; unit: string; value: number };
type Span = { source_event_id: string; trace_id: string; span_id: string; parent_span_id: string; name: string; kind: string; status_code: string; start_ns: string; duration_ns: string };
type Deployment = { source_event_id: string; time_unix_nano: string; version: string; environment_name: string; commit_sha: string; deployed_by: string };
type Health = {
  status: string;
  counts: { logs: number; error_logs: number; metrics: number; spans: number; error_spans: number; deployments: number };
  quota: { max_events_per_minute: number; current_minute_events: number; max_queue_depth: number };
  backlog: { logs: number; metrics: number; traces: number; deployments: number };
  integrations: { integration: string; last_seen_at: string; last_signal_type: string; events_accepted: number; connected: boolean }[];
};
type Tab = "logs" | "metrics" | "traces" | "deployments" | "health" | "incidents";
type IncidentSummary = {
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
type Hypothesis = {
  rank: number;
  hypothesis_key: string;
  title: string;
  confidence_score: number;
  supporting_evidence: string[];
  uncertainties: string[];
};
type IncidentDetail = {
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
type TimelineEvent = {
  time_unix_nano: string;
  signal: string;
  source_ids: Record<string, any>;
  detail: Record<string, any>;
};
type IncidentTimeline = {
  incident_id: string;
  timeline: TimelineEvent[];
  dependencies: { source_name: string; target_name: string; call_count: number }[];
  log_intelligence_status: { scoring_status: string; cnt: number }[];
};

function fmtNs(ns: string) {
  return new Date(Number(BigInt(ns) / 1000000n)).toISOString();
}

async function json(path: string, options: RequestInit = {}) {
  const r = await fetch(path, { cache: "no-store", ...options });
  if (!r.ok) throw new Error(r.status === 401 ? "Sign in with a valid account." : "Could not load the requested data.");
  return r.json();
}

function Dashboard({ token, logout }: { token: string; logout: () => void }) {
  const initialIncident = new URLSearchParams(window.location.search).get("incident") || "";
  const [services, setServices] = useState<Service[]>([]);
  const [serviceId, setServiceId] = useState("");
  const [tab, setTab] = useState<Tab>(initialIncident ? "incidents" : "logs");
  const [traceFilter, setTraceFilter] = useState("");
  const [logs, setLogs] = useState<Log[]>([]);
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [spans, setSpans] = useState<Span[]>([]);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  const [incServiceFilter, setIncServiceFilter] = useState("");
  const [incEnvFilter, setIncEnvFilter] = useState("");
  const [incStatusFilter, setIncStatusFilter] = useState("");
  const [selectedIncidentId, setSelectedIncidentId] = useState(initialIncident);
  const [incidentDetail, setIncidentDetail] = useState<IncidentDetail | null>(null);
  const [incidentTimeline, setIncidentTimeline] = useState<IncidentTimeline | null>(null);
  const [incidentError, setIncidentError] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [revision, refresh] = useState(0);

  function selectIncident(id: string) {
    setSelectedIncidentId(id);
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("incident", id);
    else url.searchParams.delete("incident");
    window.history.replaceState(null, "", url.pathname + url.search);
  }

  useEffect(() => {
    const control = new AbortController();
    const options = { headers: { Authorization: "Bearer " + token }, signal: control.signal };
    async function load() {
      setLoading(true);
      setError("");
      try {
        const list: Service[] = (await json("/api/v1/services", options)).items;
        if (!list.length) throw Error("This account has no assigned service.");
        setServices(list);
        const activeId = list.some(s => s.service === serviceId) ? serviceId : list[0].service;
        if (activeId !== serviceId) setServiceId(activeId);
        if (tab === "logs") {
          const q = traceFilter ? `?trace_id=${encodeURIComponent(traceFilter)}` : "";
          setLogs((await json(`/api/v1/services/${activeId}/logs${q}`, options)).items);
        } else if (tab === "metrics") {
          setMetrics((await json(`/api/v1/services/${activeId}/metrics`, options)).items);
        } else if (tab === "traces") {
          const q = traceFilter ? `?trace_id=${encodeURIComponent(traceFilter)}` : "";
          setSpans((await json(`/api/v1/services/${activeId}/traces${q}`, options)).items);
        } else if (tab === "deployments") {
          setDeployments((await json(`/api/v1/services/${activeId}/deployments`, options)).items);
        } else if (tab === "health") {
          setHealth(await json(`/api/v1/services/${activeId}/health`, options));
        } else {
          const params = new URLSearchParams({ limit: "100" });
          if (incServiceFilter) params.set("service", incServiceFilter);
          if (incStatusFilter) params.set("status", incStatusFilter);
          setIncidents((await json(`/api/v1/incidents?${params.toString()}`, options)).items);
        }
      } catch (e) {
        if (!control.signal.aborted) setError((e as Error).message);
      } finally {
        if (!control.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => control.abort();
  }, [token, serviceId, tab, traceFilter, incServiceFilter, incStatusFilter, revision]);

  useEffect(() => {
    if (tab !== "incidents" || !selectedIncidentId) {
      setIncidentDetail(null);
      setIncidentTimeline(null);
      setIncidentError("");
      return;
    }
    const control = new AbortController();
    const options = { headers: { Authorization: "Bearer " + token }, signal: control.signal };
    async function loadIncident() {
      setIncidentError("");
      try {
        const [detail, timeline] = await Promise.all([
          json(`/api/v1/incidents/${encodeURIComponent(selectedIncidentId)}`, options),
          json(`/api/v1/incidents/${encodeURIComponent(selectedIncidentId)}/timeline`, options),
        ]);
        setIncidentDetail(detail);
        setIncidentTimeline(timeline);
      } catch {
        if (!control.signal.aborted) {
          setIncidentDetail(null);
          setIncidentTimeline(null);
          setIncidentError("Incident not found or not accessible in this organization.");
        }
      }
    }
    void loadIncident();
    return () => control.abort();
  }, [token, tab, selectedIncidentId, revision]);

  const active = services.find(s => s.service === serviceId) ?? services[0];
  return (
    <>
      <header>
        <strong>SRE Intelligence</strong>
        <button onClick={logout}>Sign out</button>
      </header>
      <main>
        <div className="scope">
          <span>{active?.organization} / {active?.name}</span>
          {services.length > 1 && (
            <select aria-label="Service" value={serviceId} onChange={e => { setTraceFilter(""); setServiceId(e.target.value); }}>
              {services.map(s => <option key={s.service} value={s.service}>{s.name}</option>)}
            </select>
          )}
        </div>
        <section>
          <h1>{tab === "logs" ? "Service logs" : tab === "metrics" ? "Service metrics" : tab === "traces" ? "Distributed traces" : tab === "deployments" ? "Deployments" : tab === "health" ? "Health & backlog" : "Incident Center"}</h1>
          <button disabled={loading} onClick={() => refresh(x => x + 1)}>Refresh</button>
        </section>
        <div className="tabs" role="tablist">
          {(["logs", "metrics", "traces", "deployments", "health", "incidents"] as Tab[]).map(t => (
            <button key={t} role="tab" aria-selected={tab === t} className={`tab ${tab === t ? "active" : ""}`} onClick={() => setTab(t)}>
              {t === "incidents" ? "Incidents" : t[0].toUpperCase() + t.slice(1)}
            </button>
          ))}
          {traceFilter && <button className="tab" onClick={() => setTraceFilter("")}>Clear trace filter ({traceFilter.slice(0, 8)}…)</button>}
        </div>
        {error && <p role="alert">{error}</p>}
        {loading ? <p role="status">Loading telemetry…</p> : !error && tab === "logs" && (
          !logs.length ? <p>No checkout logs received.</p> :
          <div className="scroll"><table><thead><tr>{["Time (UTC)", "Severity", "Message", "Occurrence ID", "Trace ID"].map(x => <th key={x}>{x}</th>)}</tr></thead>
          <tbody>{logs.map(x => (
            <tr key={x.source_event_id}>
              <td>{fmtNs(x.time_unix_nano)}</td>
              <td>{x.severity}</td>
              <td>{x.body}</td>
              <td><code>{x.source_event_id}</code></td>
              <td>{x.trace_id ? <button className="link" onClick={() => { setTraceFilter(x.trace_id); setTab("traces"); }}><code>{x.trace_id.slice(0, 12)}…</code></button> : "—"}</td>
            </tr>
          ))}</tbody></table></div>
        )}
        {!loading && !error && tab === "metrics" && (
          !metrics.length ? <p>No metrics received.</p> :
          <div className="scroll"><table><thead><tr>{["Time (UTC)", "Metric", "Type", "Value", "Unit"].map(x => <th key={x}>{x}</th>)}</tr></thead>
          <tbody>{metrics.map(x => (
            <tr key={x.source_event_id}>
              <td>{fmtNs(x.time_unix_nano)}</td><td><code>{x.metric_name}</code></td><td>{x.metric_type}</td><td>{x.value.toFixed(3)}</td><td>{x.unit || "—"}</td>
            </tr>
          ))}</tbody></table></div>
        )}
        {!loading && !error && tab === "traces" && (
          !spans.length ? <p>No trace spans received.</p> :
          <div className="scroll"><table><thead><tr>{["Start (UTC)", "Operation", "Kind", "Status", "Duration (ms)", "Trace ID"].map(x => <th key={x}>{x}</th>)}</tr></thead>
          <tbody>{spans.map(x => (
            <tr key={x.source_event_id}>
              <td>{fmtNs(x.start_ns)}</td><td>{x.name}</td><td>{x.kind}</td><td>{x.status_code}</td>
              <td>{(Number(x.duration_ns) / 1_000_000).toFixed(2)}</td>
              <td><button className="link" onClick={() => { setTraceFilter(x.trace_id); setTab("logs"); }}><code>{x.trace_id.slice(0, 12)}…</code></button></td>
            </tr>
          ))}</tbody></table></div>
        )}
        {!loading && !error && tab === "deployments" && (
          !deployments.length ? <p>No deployment events received.</p> :
          <div className="scroll"><table><thead><tr>{["Time (UTC)", "Version", "Environment", "Commit", "Deployed by"].map(x => <th key={x}>{x}</th>)}</tr></thead>
          <tbody>{deployments.map(x => (
            <tr key={x.source_event_id}>
              <td>{fmtNs(x.time_unix_nano)}</td><td><code>{x.version}</code></td><td>{x.environment_name}</td><td><code>{x.commit_sha || "—"}</code></td><td>{x.deployed_by || "—"}</td>
            </tr>
          ))}</tbody></table></div>
        )}
        {!loading && !error && tab === "health" && health && (
          <>
            <div className="cards">
              <div className="card"><span>Status</span><strong>{health.status}</strong></div>
              <div className="card"><span>Logs (15m)</span><strong>{health.counts.logs} ({health.counts.error_logs} err)</strong></div>
              <div className="card"><span>Metrics (15m)</span><strong>{health.counts.metrics}</strong></div>
              <div className="card"><span>Spans (15m)</span><strong>{health.counts.spans} ({health.counts.error_spans} err)</strong></div>
              <div className="card"><span>Quota (1m)</span><strong>{health.quota.current_minute_events} / {health.quota.max_events_per_minute}</strong></div>
              <div className="card"><span>Queue backlog</span><strong>{health.backlog.logs + health.backlog.metrics + health.backlog.traces + health.backlog.deployments}</strong></div>
            </div>
            <h2>Integrations</h2>
            {!health.integrations.length ? <p>No collector heartbeats recorded yet.</p> :
            <div className="scroll"><table><thead><tr>{["Integration", "Connected", "Last signal", "Events accepted", "Last seen"].map(x => <th key={x}>{x}</th>)}</tr></thead>
            <tbody>{health.integrations.map(i => (
              <tr key={i.integration}>
                <td><code>{i.integration}</code></td><td>{i.connected ? "Connected" : "Disconnected"}</td>
                <td>{i.last_signal_type}</td><td>{i.events_accepted}</td><td>{new Date(i.last_seen_at).toISOString()}</td>
              </tr>
            ))}</tbody></table></div>}
          </>
        )}
        {!loading && !error && tab === "incidents" && (() => {
          const serviceName = (id: string) => services.find(s => s.service === id)?.name || id;
          const environments = Array.from(new Set(incidents.map(i => i.environment)));
          const filteredIncidents = incEnvFilter ? incidents.filter(i => i.environment === incEnvFilter) : incidents;
          const tl = incidentTimeline?.timeline || [];
          const metricEvents = tl.filter(e => e.signal === "metric_anomaly" || e.signal === "metric_interval");
          const triggerMetric = tl.find(e => e.signal === "metric_anomaly");
          const lastAnomalyIdx = metricEvents.reduce((acc, e, idx) => (e.signal === "metric_anomaly" ? idx : acc), -1);
          const recoveryMetrics = lastAnomalyIdx >= 0 ? metricEvents.slice(lastAnomalyIdx + 1).filter(e => e.signal === "metric_interval") : [];
          const spanEvents = tl.filter(e => e.signal === "trace_span");
          const deploymentEvents = tl.filter(e => e.signal === "deployment");
          return (
            <>
              <div className="filters">
                <label>Service filter
                  <select aria-label="Filter by service" value={incServiceFilter} onChange={e => setIncServiceFilter(e.target.value)}>
                    <option value="">All services</option>
                    {services.map(s => <option key={s.service} value={s.service}>{s.name}</option>)}
                  </select>
                </label>
                <label>Environment filter
                  <select aria-label="Filter by environment" value={incEnvFilter} onChange={e => setIncEnvFilter(e.target.value)}>
                    <option value="">All environments</option>
                    {environments.map(env => <option key={env} value={env}>{env}</option>)}
                  </select>
                </label>
                <label>Status filter
                  <select aria-label="Filter by status" value={incStatusFilter} onChange={e => setIncStatusFilter(e.target.value)}>
                    <option value="">All statuses</option>
                    <option value="open">open</option>
                    <option value="resolved">resolved</option>
                  </select>
                </label>
              </div>
              {!filteredIncidents.length ? <p>No incidents match the selected filters.</p> : (
                <div className="scroll"><table><thead><tr>{["Opened (UTC)", "Title", "Service", "Environment", "Status", "Resolved (UTC)", "Action"].map(x => <th key={x}>{x}</th>)}</tr></thead>
                <tbody>{filteredIncidents.map(inc => (
                  <tr key={inc.id}>
                    <td>{fmtNs(inc.first_seen_ns)}</td>
                    <td>{inc.title}</td>
                    <td>{serviceName(inc.service)}</td>
                    <td><code>{inc.environment.slice(0, 8)}…</code></td>
                    <td><span className={`badge ${inc.status}`}>{inc.status}</span></td>
                    <td>{inc.resolved_ns ? fmtNs(inc.resolved_ns) : "—"}</td>
                    <td><button className="link" onClick={() => selectIncident(inc.id)}>Inspect</button></td>
                  </tr>
                ))}</tbody></table></div>
              )}
              {incidentError && <p role="alert">{incidentError}</p>}
              {incidentDetail && (
                <div className="panel" aria-label="Incident detail">
                  <div className="hyp-head">
                    <div>
                      <h2>{incidentDetail.title}</h2>
                      <p className="muted">
                        ID: <code>{incidentDetail.id}</code> | Service: <strong>{serviceName(incidentDetail.service)}</strong> | Env: <code>{incidentDetail.environment}</code> | Status: <span className={`badge ${incidentDetail.status}`}>{incidentDetail.status}</span>
                      </p>
                    </div>
                    <button className="tab" onClick={() => selectIncident("")}>Close detail</button>
                  </div>
                  <div className="cards">
                    <div className="card"><span>Opened (UTC)</span><strong>{fmtNs(incidentDetail.first_seen_ns)}</strong></div>
                    <div className="card"><span>Last seen (UTC)</span><strong>{fmtNs(incidentDetail.last_seen_ns)}</strong></div>
                    <div className="card"><span>Resolved (UTC)</span><strong>{incidentDetail.resolved_ns ? fmtNs(incidentDetail.resolved_ns) : "Active"}</strong></div>
                    <div className="card">
                      <span>Triggering metric score</span>
                      <strong>{triggerMetric ? `${Number(triggerMetric.detail.anomaly_score).toFixed(4)} (th ${Number(triggerMetric.detail.threshold).toFixed(4)})` : "—"}</strong>
                      {triggerMetric && <span className="muted">mean {Number(triggerMetric.detail.latency_mean_ms).toFixed(1)} ms, p95 {Number(triggerMetric.detail.latency_p95_ms).toFixed(1)} ms, req={triggerMetric.detail.request_count}</span>}
                    </div>
                  </div>
                  <h3>Recovery evidence</h3>
                  {!recoveryMetrics.length ? (
                    <p className="muted">No sustained recovery intervals recorded yet (healthy streak: {incidentDetail.healthy_streak}).</p>
                  ) : (
                    <ul className="compact">
                      {recoveryMetrics.map((m, idx) => (
                        <li key={idx}>
                          <code>{fmtNs(m.time_unix_nano)}</code> — healthy interval score <code>{Number(m.detail.anomaly_score).toFixed(4)}</code> (&lt; <code>{Number(m.detail.threshold).toFixed(4)}</code>), mean latency <code>{Number(m.detail.latency_mean_ms).toFixed(1)} ms</code>, req={m.detail.request_count}
                        </li>
                      ))}
                    </ul>
                  )}
                  <h3>Ranked hypotheses</h3>
                  <p className="muted">Scores below are heuristic ranking scores, not confirmed root-cause proofs.</p>
                  {!incidentDetail.hypotheses.length ? <p className="muted">No hypotheses ranked yet.</p> : (
                    <div className="hyp-list">
                      {incidentDetail.hypotheses.map(h => (
                        <div className="hyp-card" key={h.hypothesis_key}>
                          <div className="hyp-head">
                            <strong>#{h.rank} {h.title}</strong>
                            <span className="badge">Heuristic ranking score: {Number(h.confidence_score).toFixed(2)}</span>
                          </div>
                          <p className="muted">Supporting observations:</p>
                          <ul className="compact">{h.supporting_evidence.map((ev, i) => <li key={i}>{ev}</li>)}</ul>
                          <p className="muted">Uncertainties:</p>
                          <ul className="compact">{h.uncertainties.map((u, i) => <li key={i}>{u}</li>)}</ul>
                        </div>
                      ))}
                    </div>
                  )}
                  <h3>Trace &amp; span evidence</h3>
                  {!spanEvents.length ? (
                    <p className="muted">Trace evidence is unavailable for this incident window (no incident-time parent or child spans were recorded, so span-level attribution cannot distinguish internal vs. downstream delay).</p>
                  ) : (
                    <div className="scroll"><table><thead><tr>{["Start (UTC)", "Operation", "Role", "Kind", "Duration (ms)", "Span ID", "Parent Span", "Trace"].map(x => <th key={x}>{x}</th>)}</tr></thead>
                    <tbody>{spanEvents.map((sp, i) => (
                      <tr key={sp.source_ids?.source_event_id || i}>
                        <td>{fmtNs(sp.time_unix_nano)}</td>
                        <td>{sp.detail.name}</td>
                        <td>{sp.source_ids?.parent_span_id ? "Child" : "Parent"}</td>
                        <td>{sp.detail.kind}</td>
                        <td>{Number(sp.detail.duration_ms).toFixed(2)}</td>
                        <td><code>{sp.source_ids?.span_id}</code></td>
                        <td><code>{sp.source_ids?.parent_span_id || "—"}</code></td>
                        <td>
                          {sp.source_ids?.trace_id ? (
                            <button className="link" onClick={() => {
                              setServiceId(incidentDetail.service);
                              setTraceFilter(sp.source_ids.trace_id);
                              setTab("traces");
                            }}><code>{sp.source_ids.trace_id.slice(0, 12)}…</code></button>
                          ) : "—"}
                        </td>
                      </tr>
                    ))}</tbody></table></div>
                  )}
                  <h3>Nearby deployments (context only)</h3>
                  <p className="muted">Nearby deployments are shown as operational context unless telemetry links them to the degradation.</p>
                  {!deploymentEvents.length ? (
                    <p className="muted">No nearby deployments recorded in the incident window.</p>
                  ) : (
                    <ul className="compact">
                      {deploymentEvents.map((d, i) => (
                        <li key={d.source_ids?.source_event_id || i}>
                          <code>{fmtNs(d.time_unix_nano)}</code> — version <code>{d.detail.version}</code> ({d.detail.environment}, commit <code>{d.detail.commit_sha || "—"}</code>, event <code>{d.source_ids?.source_event_id}</code>)
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </>
          );
        })()}
      </main>
    </>
  );
}

function App() {
  const [token, setToken] = useState("");
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    json("/api/v1/auth/refresh", { method: "POST" }).then(s => setToken(s.access_token))
      .catch(() => {}).finally(() => setReady(true));
  }, []);
  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    try {
      const s = await json("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(e.currentTarget))),
      });
      setToken(s.access_token);
    } catch (e) { setError((e as Error).message); }
  }
  async function logout() {
    try { await json("/api/v1/auth/logout", { method: "POST" }); }
    catch { setError("Sign-out could not be confirmed. Try again."); }
    window.history.replaceState(null, "", window.location.pathname);
    setToken("");
  }
  if (!ready) return <main>Loading session…</main>;
  if (token) return <Dashboard key={token} token={token} logout={logout} />;
  return (
    <>
      <header><strong>SRE Intelligence</strong></header>
      <main className="login">
        <h1>Sign in</h1>
        <form onSubmit={login}>
          <label>Email<input name="email" type="email" autoComplete="username" required /></label>
          <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
          {error && <p role="alert">{error}</p>}
          <button>Sign in</button>
        </form>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
