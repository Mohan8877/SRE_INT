import React, { useEffect, useRef, useState } from "react";
import { AmbientBackdrop } from "../components/AmbientBackdrop";
import { ForecastCharts } from "../components/ForecastCharts";
import { PageTransition } from "../components/PageTransition";
import { Sidebar } from "../components/Sidebar";
import { Button, IncidentRow, ScopeSelector, StatusBadge } from "../components/ui";
import { HomePage } from "./HomePage";
import {
  ArchivedReport,
  ArchivedReportSummary,
  Deployment,
  fmtNs,
  Forecast,
  ForecastReadiness,
  Health,
  IncidentDetail,
  IncidentFeedback,
  IncidentSummary,
  IncidentTimeline,
  json,
  Log,
  MeInfo,
  Metric,
  OrgMember,
  ProjectSettings,
  Service,
  Span,
  Tab,
} from "../types";

export function Dashboard({ token, logout }: { token: string; logout: () => void }) {
  const initialIncident = new URLSearchParams(window.location.search).get("incident") || "";
  const initialReport = new URLSearchParams(window.location.search).get("report") || "";
  const [me, setMe] = useState<MeInfo | null>(null);
  const [projectId, setProjectId] = useState("");
  const [services, setServices] = useState<Service[]>([]);
  const [serviceId, setServiceId] = useState("");
  const [tab, setTab] = useState<Tab>(initialIncident || initialReport ? "incidents" : "home");
  const [traceFilter, setTraceFilter] = useState("");
  const [logs, setLogs] = useState<Log[]>([]);
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [forecasts, setForecasts] = useState<Forecast[]>([]);
  const [forecastReadiness, setForecastReadiness] = useState<ForecastReadiness[]>([]);
  const [forecastEnvFilter, setForecastEnvFilter] = useState("");
  const [hoveredForecast, setHoveredForecast] = useState<Forecast | null>(null);
  const forecastReqSeq = useRef(0);
  const scopeReqSeq = useRef(0);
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
  const [incidentFeedback, setIncidentFeedback] = useState<IncidentFeedback[]>([]);
  const [incidentReports, setIncidentReports] = useState<ArchivedReportSummary[]>([]);
  const [selectedReportId, setSelectedReportId] = useState(initialReport);
  const [openedReport, setOpenedReport] = useState<ArchivedReport | null>(null);
  const [reportError, setReportError] = useState("");
  const [incidentError, setIncidentError] = useState("");
  const [settingsData, setSettingsData] = useState<ProjectSettings | null>(null);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [settingsMsg, setSettingsMsg] = useState("");
  const [settingsErr, setSettingsErr] = useState("");
  const [issuedKey, setIssuedKey] = useState<{ integration: string; environment: string; api_key: string } | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [revision, refresh] = useState(0);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const menuBtnRef = useRef<HTMLButtonElement>(null);

  function selectReport(id: string) {
    setSelectedReportId(id);
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("report", id);
    else url.searchParams.delete("report");
    window.history.replaceState(null, "", url.pathname + url.search);
  }

  function clearScopedData() {
    setLogs([]);
    setMetrics([]);
    setForecasts([]);
    setForecastReadiness([]);
    setHoveredForecast(null);
    setSpans([]);
    setDeployments([]);
    setHealth(null);
    setIncidents([]);
    setIncidentDetail(null);
    setIncidentTimeline(null);
    setIncidentFeedback([]);
    setIncidentReports([]);
    setOpenedReport(null);
    setReportError("");
    setIncidentError("");
    setSettingsData(null);
    setSettingsMsg("");
    setSettingsErr("");
  }

  function switchProject(nextProjectId: string) {
    scopeReqSeq.current += 1;
    forecastReqSeq.current += 1;
    clearScopedData();
    setTraceFilter("");
    setForecastEnvFilter("");
    setIncServiceFilter("");
    setIncEnvFilter("");
    setServiceId("");
    setProjectId(nextProjectId);
  }

  function switchService(nextServiceId: string) {
    scopeReqSeq.current += 1;
    forecastReqSeq.current += 1;
    setTraceFilter("");
    setForecastEnvFilter("");
    setForecasts([]);
    setForecastReadiness([]);
    setHoveredForecast(null);
    setHealth(null);
    setServiceId(nextServiceId);
  }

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
    const reqSeq = ++scopeReqSeq.current;
    async function load() {
      setLoading(true);
      setError("");
      try {
        const [meRes, svcRes] = await Promise.all([
          json("/api/v1/auth/me", options) as Promise<MeInfo>,
          json("/api/v1/services", options),
        ]);
        if (control.signal.aborted || reqSeq !== scopeReqSeq.current) return;
        const list: Service[] = svcRes.items;
        if (!list.length && !meRes.projects.length) throw Error("This account has no assigned service.");
        setMe(meRes);
        setServices(list);
        const activeProj = meRes.projects.some(p => p.project === projectId)
          ? projectId
          : (list[0]?.project || meRes.projects[0]?.project || "");
        if (activeProj && activeProj !== projectId) setProjectId(activeProj);
        const projServices = list.filter(s => s.project === activeProj);
        const activeId = projServices.some(s => s.service === serviceId)
          ? serviceId
          : (projServices[0]?.service || "");
        if (activeId !== serviceId) setServiceId(activeId);

        if (tab === "settings") {
          if (!activeProj) return;
          const ps = (await json(`/api/v1/projects/${activeProj}/settings`, options)) as ProjectSettings;
          if (control.signal.aborted || reqSeq !== scopeReqSeq.current) return;
          setSettingsData(ps);
          if (ps.role === "org_admin" || ps.role === "sre_engineer") {
            const mem = await json(`/api/v1/orgs/${ps.org}/members`, options);
            if (!control.signal.aborted && reqSeq === scopeReqSeq.current) setMembers(mem.items);
          } else {
            setMembers([]);
          }
        } else if (tab === "home") {
          const allowedIds = new Set(projServices.map(s => s.service));
          const q = forecastEnvFilter ? `?environment=${encodeURIComponent(forecastEnvFilter)}` : "";
          const [incRes, healthRes, fcRes, spRes] = await Promise.all([
            json("/api/v1/incidents?limit=25", options),
            activeId ? json(`/api/v1/services/${activeId}/health`, options) : Promise.resolve(null),
            activeId ? json(`/api/v1/services/${activeId}/forecasts${q}`, options) : Promise.resolve({ items: [], readiness: [] }),
            activeId ? json(`/api/v1/services/${activeId}/traces`, options) : Promise.resolve({ items: [] }),
          ]);
          if (!control.signal.aborted && reqSeq === scopeReqSeq.current) {
            setIncidents((incRes.items as IncidentSummary[]).filter(i => allowedIds.has(i.service)));
            setHealth(healthRes);
            setForecasts(fcRes.items || []);
            setForecastReadiness(fcRes.readiness || []);
            setSpans(spRes.items || []);
          }
        } else if (tab === "incidents") {
          const params = new URLSearchParams({ limit: "100" });
          if (incServiceFilter) params.set("service", incServiceFilter);
          if (incStatusFilter) params.set("status", incStatusFilter);
          const incRes = await json(`/api/v1/incidents?${params.toString()}`, options);
          if (!control.signal.aborted && reqSeq === scopeReqSeq.current) {
            const allowedIds = new Set(projServices.map(s => s.service));
            setIncidents((incRes.items as IncidentSummary[]).filter(i => allowedIds.has(i.service)));
          }
        } else if (!activeId) {
          clearScopedData();
        } else if (tab === "logs") {
          const q = traceFilter ? `?trace_id=${encodeURIComponent(traceFilter)}` : "";
          const r = await json(`/api/v1/services/${activeId}/logs${q}`, options);
          if (!control.signal.aborted && reqSeq === scopeReqSeq.current) setLogs(r.items);
        } else if (tab === "metrics") {
          const r = await json(`/api/v1/services/${activeId}/metrics`, options);
          if (!control.signal.aborted && reqSeq === scopeReqSeq.current) setMetrics(r.items);
        } else if (tab === "forecasts") {
          const seq = ++forecastReqSeq.current;
          const q = forecastEnvFilter ? `?environment=${encodeURIComponent(forecastEnvFilter)}` : "";
          const res = await json(`/api/v1/services/${activeId}/forecasts${q}`, options);
          if (!control.signal.aborted && seq === forecastReqSeq.current && reqSeq === scopeReqSeq.current) {
            setForecasts(res.items);
            setForecastReadiness(res.readiness || []);
          }
        } else if (tab === "traces") {
          const q = traceFilter ? `?trace_id=${encodeURIComponent(traceFilter)}` : "";
          const r = await json(`/api/v1/services/${activeId}/traces${q}`, options);
          if (!control.signal.aborted && reqSeq === scopeReqSeq.current) setSpans(r.items);
        } else if (tab === "deployments") {
          const r = await json(`/api/v1/services/${activeId}/deployments`, options);
          if (!control.signal.aborted && reqSeq === scopeReqSeq.current) setDeployments(r.items);
        } else if (tab === "health") {
          const r = await json(`/api/v1/services/${activeId}/health`, options);
          if (!control.signal.aborted && reqSeq === scopeReqSeq.current) setHealth(r);
        }
      } catch (e) {
        if (!control.signal.aborted && reqSeq === scopeReqSeq.current) setError((e as Error).message);
      } finally {
        if (!control.signal.aborted && reqSeq === scopeReqSeq.current) setLoading(false);
      }
    }
    void load();
    return () => control.abort();
  }, [token, projectId, serviceId, tab, traceFilter, forecastEnvFilter, incServiceFilter, incStatusFilter, revision]);

  useEffect(() => {
    setForecasts([]);
    setForecastReadiness([]);
    setHoveredForecast(null);
  }, [token, serviceId, forecastEnvFilter]);

  useEffect(() => {
    if (tab !== "forecasts" || !serviceId) return;
    const control = new AbortController();
    const timer = window.setInterval(async () => {
      const seq = ++forecastReqSeq.current;
      const q = forecastEnvFilter ? `?environment=${encodeURIComponent(forecastEnvFilter)}` : "";
      try {
        const res = await json(`/api/v1/services/${serviceId}/forecasts${q}`, {
          headers: { Authorization: "Bearer " + token },
          signal: control.signal,
        });
        if (!control.signal.aborted && seq === forecastReqSeq.current) {
          setForecasts(res.items);
          setForecastReadiness(res.readiness || []);
        }
      } catch {
        // Ignore transient background poll errors
      }
    }, 2000);
    return () => {
      control.abort();
      window.clearInterval(timer);
    };
  }, [token, serviceId, forecastEnvFilter, tab]);

  useEffect(() => {
    if (tab !== "incidents" || !selectedIncidentId) {
      setIncidentDetail(null);
      setIncidentTimeline(null);
      setIncidentFeedback([]);
      setIncidentReports([]);
      setIncidentError("");
      return;
    }
    const control = new AbortController();
    const options = { headers: { Authorization: "Bearer " + token }, signal: control.signal };
    async function loadIncident() {
      setIncidentError("");
      try {
        const [detail, timeline, fb, reps] = await Promise.all([
          json(`/api/v1/incidents/${encodeURIComponent(selectedIncidentId)}`, options),
          json(`/api/v1/incidents/${encodeURIComponent(selectedIncidentId)}/timeline`, options),
          json(`/api/v1/incidents/${encodeURIComponent(selectedIncidentId)}/feedback`, options),
          json(`/api/v1/incidents/${encodeURIComponent(selectedIncidentId)}/reports`, options),
        ]);
        setIncidentDetail(detail);
        setIncidentTimeline(timeline);
        setIncidentFeedback(fb.items || []);
        setIncidentReports(reps.items || []);
      } catch {
        if (!control.signal.aborted) {
          setIncidentDetail(null);
          setIncidentTimeline(null);
          setIncidentFeedback([]);
          setIncidentReports([]);
          setIncidentError("Incident not found or not accessible in this organization.");
        }
      }
    }
    void loadIncident();
    return () => control.abort();
  }, [token, tab, selectedIncidentId, revision]);

  useEffect(() => {
    if (tab !== "incidents" || !selectedReportId) {
      setOpenedReport(null);
      setReportError("");
      return;
    }
    const control = new AbortController();
    const options = { headers: { Authorization: "Bearer " + token }, signal: control.signal };
    async function loadReport() {
      setReportError("");
      try {
        const rep = await json(`/api/v1/reports/${encodeURIComponent(selectedReportId)}`, options);
        setOpenedReport(rep);
      } catch {
        if (!control.signal.aborted) {
          setOpenedReport(null);
          setReportError("Report not found or not accessible with your current grants.");
        }
      }
    }
    void loadReport();
    return () => control.abort();
  }, [token, tab, selectedReportId, revision]);

  const activeProject = me?.projects.find(p => p.project === projectId) ?? me?.projects[0];
  const projectServices = services.filter(s => !activeProject || s.project === activeProject.project);
  const active = projectServices.find(s => s.service === serviceId) ?? projectServices[0];
  const activeRole = activeProject?.role || me?.memberships[0]?.role || "viewer";

  async function apiMutate(path: string, method: string, body?: unknown) {
    setSettingsMsg("");
    setSettingsErr("");
    const r = await fetch(path, {
      method,
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    if (!r.ok) {
      const txt = await r.text();
      throw new Error(`${r.status}: ${txt}`);
    }
    return r.json();
  }

  const heading =
    tab === "home"
      ? "Service overview"
      : tab === "logs"
        ? "Service logs"
        : tab === "metrics"
          ? "Service metrics"
          : tab === "forecasts"
            ? "Live forecasts"
            : tab === "traces"
              ? "Distributed traces"
              : tab === "deployments"
                ? "Deployments"
                : tab === "health"
                  ? "Health & backlog"
                  : tab === "incidents"
                    ? "Incident Center"
                    : "Onboarding & Settings";

  const homeEnvs = Array.from(
    new Set([
      ...forecastReadiness.map(r => r.environment),
      ...forecasts.map(f => f.environment),
      ...incidents.map(i => i.environment),
    ].filter(Boolean))
  );

  return (
    <div className="console-layout">
      <Sidebar
        tab={tab}
        onSelect={setTab}
        email={me?.email}
        role={activeRole}
        onLogout={() => {
          scopeReqSeq.current += 1;
          clearScopedData();
          logout();
        }}
        traceFilter={traceFilter}
        onClearTraceFilter={() => setTraceFilter("")}
        drawerOpen={drawerOpen}
        onCloseDrawer={() => setDrawerOpen(false)}
        returnFocusRef={menuBtnRef}
      />

      <div className="console-main-wrap">
        <header className="console-topbar">
          <AmbientBackdrop variant="header" local />
          <div className="page-layer" style={{ display: "flex", alignItems: "center", gap: "0.75rem", width: "100%", flexWrap: "wrap" }}>
            <Button
              ref={menuBtnRef}
              type="button"
              variant="secondary"
              className="mobile-menu-btn"
              aria-label="Open navigation menu"
              aria-expanded={drawerOpen}
              onClick={() => setDrawerOpen(true)}
            >
              Menu
            </Button>
            <ScopeSelector
              me={me}
              active={active}
              activeProject={activeProject}
              projectServices={projectServices}
              serviceId={serviceId}
              environments={homeEnvs}
              environment={forecastEnvFilter}
              onSwitchProject={switchProject}
              onSwitchService={switchService}
              onSwitchEnvironment={env => {
                setForecastEnvFilter(env);
                setIncEnvFilter(env);
              }}
            />
          </div>
        </header>

        <main className="console-content">
          <PageTransition routeKey={tab}>
            <div className="hyp-head" style={{ marginBottom: "1rem" }}>
              <h1 tabIndex={-1}>{heading}</h1>
              <Button type="button" variant="secondary" disabled={loading} onClick={() => refresh(x => x + 1)}>
                Refresh
              </Button>
            </div>

            {error && <p role="alert">{error}</p>}
            {loading ? (
              <p role="status">Loading telemetry…</p>
            ) : (
              !error &&
              tab === "home" && (
                <HomePage
                  active={active}
                  health={health}
                  forecasts={forecasts}
                  forecastReadiness={forecastReadiness}
                  hoveredForecast={hoveredForecast}
                  onHoverForecast={setHoveredForecast}
                  spans={spans}
                  incidents={incidents}
                  services={services}
                  onInspectIncident={id => {
                    selectIncident(id);
                    setTab("incidents");
                  }}
                  onOpenTrace={tid => {
                    setTraceFilter(tid);
                    setTab("traces");
                  }}
                  onNavigateTab={setTab}
                />
              )
            )}

        {!loading && !error && tab === "logs" && (
          !logs.length ? (
            <p>No checkout logs received.</p>
          ) : (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {["Time (UTC)", "Severity", "Message", "Occurrence ID", "Trace ID"].map(x => (
                      <th key={x}>{x}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {logs.map(x => (
                    <tr key={x.source_event_id}>
                      <td>{fmtNs(x.time_unix_nano)}</td>
                      <td>{x.severity}</td>
                      <td>{x.body}</td>
                      <td>
                        <code>{x.source_event_id}</code>
                      </td>
                      <td>
                        {x.trace_id ? (
                          <button
                            className="link"
                            onClick={() => {
                              setTraceFilter(x.trace_id);
                              setTab("traces");
                            }}
                          >
                            <code>{x.trace_id.slice(0, 12)}…</code>
                          </button>
                        ) : (
                          "—"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}

        {!loading && !error && tab === "metrics" && (
          !metrics.length ? (
            <p>No metrics received.</p>
          ) : (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {["Time (UTC)", "Metric", "Type", "Value", "Unit"].map(x => (
                      <th key={x}>{x}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {metrics.map(x => (
                    <tr key={x.source_event_id}>
                      <td>{fmtNs(x.time_unix_nano)}</td>
                      <td>
                        <code>{x.metric_name}</code>
                      </td>
                      <td>{x.metric_type}</td>
                      <td>{x.value.toFixed(3)}</td>
                      <td>{x.unit || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}

        {!loading && !error && tab === "forecasts" && (
          <>
            <div className="filters">
              <label>
                Environment filter
                <select
                  aria-label="Forecast environment"
                  value={forecastEnvFilter}
                  onChange={e => {
                    setForecasts([]);
                    setForecastReadiness([]);
                    setHoveredForecast(null);
                    setForecastEnvFilter(e.target.value);
                  }}
                >
                  <option value="">All environments</option>
                  {Array.from(new Set([...forecastReadiness.map(r => r.environment), ...forecasts.map(f => f.environment)])).map(env => (
                    <option key={env} value={env}>
                      {env}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {!forecastReadiness.length ? (
              <p className="muted" role="status">
                Warm-up / missing data: no complete 2s metric buckets recorded yet (5 consecutive buckets required).
              </p>
            ) : (
              <div className="cards">
                {forecastReadiness.map(r => (
                  <div className="card" key={r.environment || "unknown"}>
                    <span>
                      Env <code>{(r.environment || "unknown").slice(0, 8)}…</code> ({r.state})
                    </span>
                    <strong>
                      {r.consecutive_buckets} / {r.required_buckets} buckets
                    </strong>
                    <span className="muted">{r.message}</span>
                  </div>
                ))}
              </div>
            )}
            {!forecasts.length ? (
              <p>No forecasts issued yet (requires 5 complete, consecutive 2-second buckets without gaps).</p>
            ) : (
              <>
                <ForecastCharts forecasts={forecasts} hovered={hoveredForecast} onHover={setHoveredForecast} />
                <div className="scroll">
                  <table>
                    <thead>
                      <tr>
                        {[
                          "Target time (UTC)",
                          "Last input (UTC)",
                          "Issued (UTC)",
                          "Artifact",
                          "Status",
                          "Latency forecast (ms)",
                          "90% interval (ms)",
                          "Observed latency (ms)",
                          "Request count (req/bucket)",
                        ].map(x => (
                          <th key={x}>{x}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {forecasts.map(f => (
                        <tr key={f.id}>
                          <td>{fmtNs(f.target_bucket_ns)}</td>
                          <td>{fmtNs(f.last_input_bucket_ns)}</td>
                          <td>{new Date(f.issued_at).toISOString()}</td>
                          <td>
                            <code>{f.artifact_version}</code>
                          </td>
                          <td>
                            <StatusBadge status={f.status === "observed" ? "resolved" : "open"} label={f.status} />
                          </td>
                          <td>{f.forecast_latency_mean_ms.toFixed(2)}</td>
                          <td>
                            [{f.pi90_lower_ms.toFixed(2)}, {f.pi90_upper_ms.toFixed(2)}]
                          </td>
                          <td>{f.actual_latency_mean_ms !== null ? f.actual_latency_mean_ms.toFixed(2) : "Pending"}</td>
                          <td>
                            {f.forecast_request_count.toFixed(1)} pred /{" "}
                            {f.actual_request_count !== null ? `${f.actual_request_count.toFixed(1)} obs` : "Pending"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </>
        )}

        {!loading && !error && tab === "traces" && (
          !spans.length ? (
            <p>No trace spans received.</p>
          ) : (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {["Start (UTC)", "Operation", "Kind", "Status", "Duration (ms)", "Trace ID"].map(x => (
                      <th key={x}>{x}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {spans.map(x => (
                    <tr key={x.source_event_id}>
                      <td>{fmtNs(x.start_ns)}</td>
                      <td>{x.name}</td>
                      <td>{x.kind}</td>
                      <td>{x.status_code}</td>
                      <td>{(Number(x.duration_ns) / 1_000_000).toFixed(2)}</td>
                      <td>
                        <button
                          className="link"
                          onClick={() => {
                            setTraceFilter(x.trace_id);
                            setTab("logs");
                          }}
                        >
                          <code>{x.trace_id.slice(0, 12)}…</code>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}

        {!loading && !error && tab === "deployments" && (
          !deployments.length ? (
            <p>No deployment events received.</p>
          ) : (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {["Time (UTC)", "Version", "Environment", "Commit", "Deployed by"].map(x => (
                      <th key={x}>{x}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {deployments.map(x => (
                    <tr key={x.source_event_id}>
                      <td>{fmtNs(x.time_unix_nano)}</td>
                      <td>
                        <code>{x.version}</code>
                      </td>
                      <td>{x.environment_name}</td>
                      <td>
                        <code>{x.commit_sha || "—"}</code>
                      </td>
                      <td>{x.deployed_by || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}

        {!loading && !error && tab === "health" && health && (
          <>
            <div className="cards">
              <div className="card">
                <span>Status</span>
                <strong>{health.status}</strong>
              </div>
              <div className="card">
                <span>Logs (15m)</span>
                <strong>
                  {health.counts.logs} ({health.counts.error_logs} err)
                </strong>
              </div>
              <div className="card">
                <span>Metrics (15m)</span>
                <strong>{health.counts.metrics}</strong>
              </div>
              <div className="card">
                <span>Spans (15m)</span>
                <strong>
                  {health.counts.spans} ({health.counts.error_spans} err)
                </strong>
              </div>
              <div className="card">
                <span>Quota (1m)</span>
                <strong>
                  {health.quota.current_minute_events} / {health.quota.max_events_per_minute}
                </strong>
              </div>
              <div className="card">
                <span>Queue backlog</span>
                <strong>
                  {health.backlog.logs + health.backlog.metrics + health.backlog.traces + health.backlog.deployments}
                </strong>
              </div>
            </div>
            <h2>Integrations</h2>
            {!health.integrations.length ? (
              <p>No collector heartbeats recorded yet.</p>
            ) : (
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      {["Integration", "Connected", "Last signal", "Events accepted", "Last seen"].map(x => (
                        <th key={x}>{x}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {health.integrations.map(i => (
                      <tr key={i.integration}>
                        <td>
                          <code>{i.integration}</code>
                        </td>
                        <td>{i.connected ? "Connected" : "Disconnected"}</td>
                        <td>{i.last_signal_type}</td>
                        <td>{i.events_accepted}</td>
                        <td>{new Date(i.last_seen_at).toISOString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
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
          const recoveryMetrics =
            lastAnomalyIdx >= 0 ? metricEvents.slice(lastAnomalyIdx + 1).filter(e => e.signal === "metric_interval") : [];
          const spanEvents = tl.filter(e => e.signal === "trace_span");
          const deploymentEvents = tl.filter(e => e.signal === "deployment");
          return (
            <>
              <div className="filters">
                <label>
                  Service filter
                  <select aria-label="Filter by service" value={incServiceFilter} onChange={e => setIncServiceFilter(e.target.value)}>
                    <option value="">All services</option>
                    {services.map(s => (
                      <option key={s.service} value={s.service}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Environment filter
                  <select aria-label="Filter by environment" value={incEnvFilter} onChange={e => setIncEnvFilter(e.target.value)}>
                    <option value="">All environments</option>
                    {environments.map(env => (
                      <option key={env} value={env}>
                        {env}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Status filter
                  <select aria-label="Filter by status" value={incStatusFilter} onChange={e => setIncStatusFilter(e.target.value)}>
                    <option value="">All statuses</option>
                    <option value="open">open</option>
                    <option value="resolved">resolved</option>
                  </select>
                </label>
              </div>
              {!filteredIncidents.length ? (
                <p>No incidents match the selected filters.</p>
              ) : (
                <div className="scroll">
                  <table>
                    <thead>
                      <tr>
                        {["Status", "Service", "Title", "Opened (UTC)", "Environment", "Resolved (UTC)", "Action"].map(x => (
                          <th key={x}>{x}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {filteredIncidents.map(inc => (
                        <IncidentRow
                          key={inc.id}
                          inc={inc}
                          serviceLabel={serviceName(inc.service)}
                          onInspect={selectIncident}
                        />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {incidentError && <p role="alert">{incidentError}</p>}
              {incidentDetail && (() => {
                const leadHyp = incidentDetail.hypotheses[0];
                const leadSpan = spanEvents.find(sp => sp.source_ids?.trace_id);
                return (
                  <div className="panel" aria-label="Incident detail">
                    <div className="hyp-head">
                      <div>
                        <h2>{incidentDetail.title}</h2>
                        <p className="muted">
                          Service: <strong>{serviceName(incidentDetail.service)}</strong> | Status:{" "}
                          <StatusBadge status={incidentDetail.status} />
                        </p>
                      </div>
                      <Button type="button" variant="secondary" onClick={() => selectIncident("")}>
                        Close detail
                      </Button>
                    </div>

                    {leadHyp && (
                      <div className="hyp-card lead-hyp" aria-label="Leading hypothesis">
                        <div className="hyp-head">
                          <strong>
                            Leading hypothesis: #{leadHyp.rank} {leadHyp.title}
                          </strong>
                          <span className="badge">Heuristic ranking score: {Number(leadHyp.confidence_score).toFixed(2)}</span>
                        </div>
                        <p className="muted" style={{ marginTop: "0.4rem" }}>
                          Heuristic ranking score (not a confirmed root-cause proof).{" "}
                          {leadSpan ? (
                            <>
                              Supporting trace:{" "}
                              <button
                                className="link"
                                onClick={() => {
                                  setServiceId(incidentDetail.service);
                                  setTraceFilter(leadSpan.source_ids.trace_id);
                                  setTab("traces");
                                }}
                              >
                                <code>{leadSpan.source_ids.trace_id.slice(0, 12)}…</code>
                              </button>
                            </>
                          ) : (
                            "Trace evidence is unavailable for this incident window."
                          )}
                        </p>
                        <ul className="compact">
                          {leadHyp.supporting_evidence.map((ev, i) => (
                            <li key={i}>{ev}</li>
                          ))}
                        </ul>
                        {leadHyp.uncertainties.length > 0 && (
                          <>
                            <p className="muted">Uncertainties:</p>
                            <ul className="compact">
                              {leadHyp.uncertainties.map((u, i) => (
                                <li key={i}>{u}</li>
                              ))}
                            </ul>
                          </>
                        )}
                      </div>
                    )}

                    <div className="cards">
                      <div className="card">
                        <span>Opened (UTC)</span>
                        <strong>{fmtNs(incidentDetail.first_seen_ns)}</strong>
                      </div>
                      <div className="card">
                        <span>Last seen (UTC)</span>
                        <strong>{fmtNs(incidentDetail.last_seen_ns)}</strong>
                      </div>
                      <div className="card">
                        <span>Resolved (UTC)</span>
                        <strong>{incidentDetail.resolved_ns ? fmtNs(incidentDetail.resolved_ns) : "Active"}</strong>
                      </div>
                      <div className="card">
                        <span>Triggering metric score</span>
                        <strong>
                          {triggerMetric
                            ? `${Number(triggerMetric.detail.anomaly_score).toFixed(4)} (th ${Number(triggerMetric.detail.threshold).toFixed(4)})`
                            : "—"}
                        </strong>
                        {triggerMetric && (
                          <span className="muted">
                            mean {Number(triggerMetric.detail.latency_mean_ms).toFixed(1)} ms, p95{" "}
                            {Number(triggerMetric.detail.latency_p95_ms).toFixed(1)} ms, req={triggerMetric.detail.request_count}
                          </span>
                        )}
                      </div>
                    </div>

                    <details className="detail-section" open>
                      <summary>All ranked hypotheses ({incidentDetail.hypotheses.length})</summary>
                      <p className="muted">Scores below are heuristic ranking scores, not confirmed root-cause proofs.</p>
                      {!incidentDetail.hypotheses.length ? (
                        <p className="muted">No hypotheses ranked yet.</p>
                      ) : (
                        <div className="hyp-list">
                          {incidentDetail.hypotheses.map(h => (
                            <div className="hyp-card" key={h.hypothesis_key}>
                              <div className="hyp-head">
                                <strong>
                                  #{h.rank} {h.title}
                                </strong>
                                <span className="badge">Heuristic ranking score: {Number(h.confidence_score).toFixed(2)}</span>
                              </div>
                              <p className="muted">Supporting observations:</p>
                              <ul className="compact">
                                {h.supporting_evidence.map((ev, i) => (
                                  <li key={i}>{ev}</li>
                                ))}
                              </ul>
                              <p className="muted">Uncertainties:</p>
                              <ul className="compact">
                                {h.uncertainties.map((u, i) => (
                                  <li key={i}>{u}</li>
                                ))}
                              </ul>
                            </div>
                          ))}
                        </div>
                      )}
                    </details>

                    <details className="detail-section" open>
                      <summary>Trace &amp; span evidence ({spanEvents.length})</summary>
                      {!spanEvents.length ? (
                        <p className="muted">
                          Trace evidence is unavailable for this incident window (no incident-time parent or child spans were recorded, so span-level attribution cannot distinguish internal vs. downstream delay).
                        </p>
                      ) : (
                        <div className="scroll">
                          <table>
                            <thead>
                              <tr>
                                {["Start (UTC)", "Operation", "Role", "Kind", "Duration (ms)", "Span ID", "Parent Span", "Trace"].map(x => (
                                  <th key={x}>{x}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {spanEvents.map((sp, i) => (
                                <tr key={sp.source_ids?.source_event_id || i}>
                                  <td>{fmtNs(sp.time_unix_nano)}</td>
                                  <td>{sp.detail.name}</td>
                                  <td>{sp.source_ids?.parent_span_id ? "Child" : "Parent"}</td>
                                  <td>{sp.detail.kind}</td>
                                  <td>{Number(sp.detail.duration_ms).toFixed(2)}</td>
                                  <td>
                                    <code>{sp.source_ids?.span_id}</code>
                                  </td>
                                  <td>
                                    <code>{sp.source_ids?.parent_span_id || "—"}</code>
                                  </td>
                                  <td>
                                    {sp.source_ids?.trace_id ? (
                                      <button
                                        className="link"
                                        onClick={() => {
                                          setServiceId(incidentDetail.service);
                                          setTraceFilter(sp.source_ids.trace_id);
                                          setTab("traces");
                                        }}
                                      >
                                        <code>{sp.source_ids.trace_id.slice(0, 12)}…</code>
                                      </button>
                                    ) : (
                                      "—"
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </details>

                    <details className="detail-section">
                      <summary>Recovery evidence ({recoveryMetrics.length}) &amp; raw identifiers</summary>
                      <p className="muted">
                        Incident ID: <code>{incidentDetail.id}</code> | Environment: <code>{incidentDetail.environment}</code>
                      </p>
                      {!recoveryMetrics.length ? (
                        <p className="muted">No sustained recovery intervals recorded yet (healthy streak: {incidentDetail.healthy_streak}).</p>
                      ) : (
                        <ul className="compact">
                          {recoveryMetrics.map((m, idx) => (
                            <li key={idx}>
                              <code>{fmtNs(m.time_unix_nano)}</code> — healthy interval score{" "}
                              <code>{Number(m.detail.anomaly_score).toFixed(4)}</code> (&lt;{" "}
                              <code>{Number(m.detail.threshold).toFixed(4)}</code>), mean latency{" "}
                              <code>{Number(m.detail.latency_mean_ms).toFixed(1)} ms</code>, req={m.detail.request_count}
                            </li>
                          ))}
                        </ul>
                      )}
                    </details>

                    <details className="detail-section">
                      <summary>Nearby deployments (context only) ({deploymentEvents.length})</summary>
                      <p className="muted">
                        Nearby deployments are shown as operational context unless telemetry links them to the degradation.
                      </p>
                      {!deploymentEvents.length ? (
                        <p className="muted">No nearby deployments recorded in the incident window.</p>
                      ) : (
                        <ul className="compact">
                          {deploymentEvents.map((d, i) => (
                            <li key={d.source_ids?.source_event_id || i}>
                              <code>{fmtNs(d.time_unix_nano)}</code> — version <code>{d.detail.version}</code> ({d.detail.environment},
                              commit <code>{d.detail.commit_sha || "—"}</code>, event <code>{d.source_ids?.source_event_id}</code>)
                            </li>
                          ))}
                        </ul>
                      )}
                    </details>

                    <h3>Operator assessment &amp; investigation notes</h3>
                    {!incidentFeedback.length ? (
                      <p className="muted">No operator assessments recorded yet.</p>
                    ) : (
                      <ul className="compact" data-testid="feedback-list">
                        {incidentFeedback.map(fb => (
                          <li key={fb.id}>
                            <span className="badge">{fb.category}</span> {fb.note || "(no note)"} —{" "}
                            <span className="muted">
                              {fb.author_email} at {new Date(fb.created_at).toISOString()}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                    {activeRole === "viewer" ? (
                      <p className="muted">Read-only: Viewer role cannot submit incident assessments or archive reports.</p>
                    ) : (
                      <form
                        className="filters"
                        onSubmit={async e => {
                          e.preventDefault();
                          const form = e.currentTarget;
                          const fd = new FormData(form);
                          try {
                            await apiMutate(`/api/v1/incidents/${incidentDetail.id}/feedback`, "POST", {
                              category: String(fd.get("category") || "true_positive"),
                              note: String(fd.get("note") || ""),
                            });
                            form.reset();
                            refresh(x => x + 1);
                          } catch (err) {
                            setIncidentError((err as Error).message);
                          }
                        }}
                      >
                        <label>
                          Assessment category
                          <select name="category" defaultValue="true_positive">
                            <option value="true_positive">true_positive</option>
                            <option value="false_positive">false_positive</option>
                            <option value="known_recurring_issue">known_recurring_issue</option>
                            <option value="unknown">unknown</option>
                            <option value="resolved">resolved</option>
                          </select>
                        </label>
                        <label>
                          Investigation note
                          <input name="note" placeholder="Confirmed delay in handler" />
                        </label>
                        <Button type="submit">Submit assessment</Button>
                      </form>
                    )}

                    <h3>Archived investigation reports</h3>
                    {activeRole !== "viewer" && (
                      <p>
                        <Button
                          type="button"
                          onClick={async () => {
                            try {
                              const rep = await apiMutate(`/api/v1/incidents/${incidentDetail.id}/reports`, "POST");
                              selectReport(rep.id);
                              refresh(x => x + 1);
                            } catch (err) {
                              setIncidentError((err as Error).message);
                            }
                          }}
                        >
                          Archive report
                        </Button>
                      </p>
                    )}
                    {!incidentReports.length ? (
                      <p className="muted">No archived reports yet.</p>
                    ) : (
                      <div className="scroll">
                        <table>
                          <thead>
                            <tr>
                              {["Version", "Created (UTC)", "Author", "Actions"].map(x => (
                                <th key={x}>{x}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {incidentReports.map(rep => (
                              <tr key={rep.id}>
                                <td>
                                  <strong>v{rep.version}</strong>
                                </td>
                                <td>{new Date(rep.created_at).toISOString()}</td>
                                <td>{rep.author_email}</td>
                                <td>
                                  <div className="scope-controls">
                                    <button type="button" className="link" onClick={() => selectReport(rep.id)}>
                                      Open snapshot
                                    </button>
                                    <button
                                      type="button"
                                      className="link"
                                      onClick={async () => {
                                        const r = await fetch(`/api/v1/reports/${rep.id}/download`, {
                                          headers: { Authorization: "Bearer " + token },
                                        });
                                        if (!r.ok) {
                                          setReportError("Report download denied or unavailable.");
                                          return;
                                        }
                                        const blob = await r.blob();
                                        const a = document.createElement("a");
                                        a.href = URL.createObjectURL(blob);
                                        a.download = `incident-${rep.incident_id}-v${rep.version}.json`;
                                        a.click();
                                      }}
                                    >
                                      Download JSON
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                );
              })()}
              {reportError && <p role="alert">{reportError}</p>}
              {openedReport && (
                <div className="panel" data-testid="report-snapshot" aria-label="Archived report snapshot">
                  <div className="hyp-head">
                    <div>
                      <h2>Archived Report v{openedReport.version}</h2>
                      <p className="muted">
                        Report ID: <code>{openedReport.id}</code> | Created: {new Date(openedReport.created_at).toISOString()} |
                        Author: {openedReport.author_email}
                      </p>
                    </div>
                    <Button type="button" variant="secondary" onClick={() => selectReport("")}>
                      Close snapshot
                    </Button>
                  </div>
                  {openedReport.snapshot.triggering_score && (
                    <p className="muted">
                      Triggering score: <code>{Number(openedReport.snapshot.triggering_score.anomaly_score).toFixed(4)}</code> (th{" "}
                      <code>{Number(openedReport.snapshot.triggering_score.threshold).toFixed(4)}</code>) | Model:{" "}
                      <code>{openedReport.snapshot.triggering_score.model_name || "isolation-forest"}</code> v
                      <code>{openedReport.snapshot.triggering_score.version || "1.0.0"}</code>
                    </p>
                  )}
                  <p className="muted">
                    Supporting evidence IDs: {openedReport.snapshot.supporting_evidence_ids.length} | Recovery intervals:{" "}
                    {openedReport.snapshot.recovery_evidence.length} | Hypotheses: {openedReport.snapshot.hypotheses.length}
                  </p>
                  <h3>Captured operator feedback ({openedReport.snapshot.operator_feedback.length})</h3>
                  {!openedReport.snapshot.operator_feedback.length ? (
                    <p className="muted">None at archive time.</p>
                  ) : (
                    <ul className="compact">
                      {openedReport.snapshot.operator_feedback.map(fb => (
                        <li key={fb.id}>
                          <span className="badge">{fb.category}</span> {fb.note || "(no note)"} — {fb.author_email}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </>
          );
        })()}

        {!loading && !error && tab === "settings" && settingsData && (
          <div className="panel" aria-label="Onboarding and settings">
            <h2>Project Onboarding &amp; Configuration</h2>
            <p className="muted">
              Organization: <strong>{settingsData.organization}</strong> | Project: <strong>{settingsData.name}</strong> (
              <code>{settingsData.project}</code>) | Your role: <span className="badge">{settingsData.role}</span>
            </p>
            {settingsMsg && <p role="status">{settingsMsg}</p>}
            {settingsErr && <p role="alert">{settingsErr}</p>}

            <h3>1. Project Settings &amp; Quotas</h3>
            {settingsData.role !== "org_admin" && (
              <p className="muted">Read-only: Organization Admin role required to modify project settings.</p>
            )}
            <form
              className="filters"
              onSubmit={async e => {
                e.preventDefault();
                const fd = new FormData(e.currentTarget);
                try {
                  await apiMutate(`/api/v1/projects/${settingsData.project}/settings`, "PUT", {
                    name: String(fd.get("name") || ""),
                    max_events_per_minute: Number(fd.get("max_events_per_minute")),
                    max_queue_depth: Number(fd.get("max_queue_depth")),
                  });
                  setSettingsMsg("Project settings saved.");
                  refresh(x => x + 1);
                } catch (err) {
                  setSettingsErr((err as Error).message);
                }
              }}
            >
              <label>
                Project name
                <input name="name" defaultValue={settingsData.name} disabled={settingsData.role !== "org_admin"} required />
              </label>
              <label>
                Max events / minute
                <input
                  name="max_events_per_minute"
                  type="number"
                  defaultValue={settingsData.max_events_per_minute}
                  disabled={settingsData.role !== "org_admin"}
                  required
                />
              </label>
              <label>
                Max queue depth
                <input
                  name="max_queue_depth"
                  type="number"
                  defaultValue={settingsData.max_queue_depth}
                  disabled={settingsData.role !== "org_admin"}
                  required
                />
              </label>
              {settingsData.role === "org_admin" && <Button type="submit">Save settings</Button>}
            </form>

            {settingsData.role === "org_admin" && (
              <>
                <h3>2. Create New Project</h3>
                <form
                  className="filters"
                  onSubmit={async e => {
                    e.preventDefault();
                    const form = e.currentTarget;
                    const fd = new FormData(form);
                    try {
                      const created = await apiMutate(`/api/v1/orgs/${settingsData.org}/projects`, "POST", {
                        name: String(fd.get("project_name") || ""),
                      });
                      setSettingsMsg(`Created project ${created.name}`);
                      form.reset();
                      switchProject(created.project);
                      refresh(x => x + 1);
                    } catch (err) {
                      setSettingsErr((err as Error).message);
                    }
                  }}
                >
                  <label>
                    New project name
                    <input name="project_name" placeholder="payments-prod" required />
                  </label>
                  <Button type="submit">Create project</Button>
                </form>
              </>
            )}

            <h3>3. Services &amp; Integrations</h3>
            {(settingsData.role === "org_admin" || settingsData.role === "sre_engineer") && (
              <form
                className="filters"
                onSubmit={async e => {
                  e.preventDefault();
                  const form = e.currentTarget;
                  const fd = new FormData(form);
                  try {
                    const s = await apiMutate(`/api/v1/projects/${settingsData.project}/services`, "POST", {
                      name: String(fd.get("service_name") || ""),
                    });
                    setSettingsMsg(`Registered service ${s.name}`);
                    form.reset();
                    refresh(x => x + 1);
                  } catch (err) {
                    setSettingsErr((err as Error).message);
                  }
                }}
              >
                <label>
                  Register service
                  <input name="service_name" placeholder="billing-api" required />
                </label>
                <Button type="submit">Add service</Button>
              </form>
            )}
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {["Service", "Service ID", "Action"].map(x => (
                      <th key={x}>{x}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {settingsData.services.map(s => (
                    <tr key={s.service}>
                      <td>
                        <strong>{s.name}</strong>
                      </td>
                      <td>
                        <code>{s.service}</code>
                      </td>
                      <td>
                        {settingsData.role === "org_admin" || settingsData.role === "sre_engineer" ? (
                          <button
                            className="link"
                            onClick={async () => {
                              try {
                                const res = await apiMutate(`/api/v1/services/${s.service}/integrations`, "POST");
                                setIssuedKey(res);
                                setSettingsMsg(`Issued integration key for ${s.name}`);
                                refresh(x => x + 1);
                              } catch (err) {
                                setSettingsErr((err as Error).message);
                              }
                            }}
                          >
                            Issue integration key
                          </button>
                        ) : (
                          "Read-only"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {issuedKey && (
              <p className="muted" data-testid="issued-key">
                New integration key (env <code>{issuedKey.environment}</code>, save now, shown once):{" "}
                <code>{issuedKey.api_key}</code>
              </p>
            )}

            {settingsData.integrations.length > 0 && (
              <div className="scroll" style={{ marginTop: "0.75rem" }}>
                <table>
                  <thead>
                    <tr>
                      {["Integration", "Service", "Environment", "Active keys", "Actions"].map(x => (
                        <th key={x}>{x}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {settingsData.integrations.map(ig => (
                      <tr key={ig.integration}>
                        <td>
                          <code>{ig.integration}</code>
                        </td>
                        <td>{ig.service_name}</td>
                        <td>
                          <code>{ig.environment}</code>
                        </td>
                        <td>{ig.active_keys}</td>
                        <td>
                          {settingsData.role === "org_admin" || settingsData.role === "sre_engineer" ? (
                            <div className="scope-controls">
                              <button
                                className="link"
                                onClick={async () => {
                                  try {
                                    const res = await apiMutate(`/api/v1/integrations/${ig.integration}/rotate`, "POST");
                                    setIssuedKey({ integration: res.integration, environment: ig.environment, api_key: res.api_key });
                                    setSettingsMsg(`Rotated key for ${ig.service_name}`);
                                    refresh(x => x + 1);
                                  } catch (err) {
                                    setSettingsErr((err as Error).message);
                                  }
                                }}
                              >
                                Rotate key
                              </button>
                              <Button
                                type="button"
                                variant="danger"
                                onClick={async () => {
                                  try {
                                    await apiMutate(`/api/v1/integrations/${ig.integration}/revoke`, "POST");
                                    setSettingsMsg(`Revoked keys for integration ${ig.integration}`);
                                    refresh(x => x + 1);
                                  } catch (err) {
                                    setSettingsErr((err as Error).message);
                                  }
                                }}
                              >
                                Revoke keys
                              </Button>
                            </div>
                          ) : (
                            "Read-only"
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <h3>Session Security</h3>
            <p className="muted">Revoke all active sessions for your account across browsers and tokens.</p>
            <Button
              type="button"
              variant="danger"
              onClick={async () => {
                try {
                  await apiMutate("/api/v1/auth/sessions/revoke-all", "POST");
                  logout();
                } catch (err) {
                  setSettingsErr((err as Error).message);
                }
              }}
            >
              Revoke all sessions
            </Button>

            {settingsData.role === "org_admin" && (
              <>
                <h3>4. Organization Members &amp; Service Grants</h3>
                <form
                  className="filters"
                  onSubmit={async e => {
                    e.preventDefault();
                    const form = e.currentTarget;
                    const fd = new FormData(form);
                    try {
                      await apiMutate(`/api/v1/orgs/${settingsData.org}/members`, "POST", {
                        email: String(fd.get("email") || ""),
                        role: String(fd.get("role") || "viewer"),
                        password: String(fd.get("password") || "") || undefined,
                      });
                      setSettingsMsg("Member role saved.");
                      form.reset();
                      refresh(x => x + 1);
                    } catch (err) {
                      setSettingsErr((err as Error).message);
                    }
                  }}
                >
                  <label>
                    Member email
                    <input name="email" type="email" placeholder="dev@sre.local" required />
                  </label>
                  <label>
                    Role
                    <select name="role" defaultValue="developer">
                      <option value="org_admin">org_admin</option>
                      <option value="sre_engineer">sre_engineer</option>
                      <option value="developer">developer</option>
                      <option value="viewer">viewer</option>
                    </select>
                  </label>
                  <label>
                    Password (new user)
                    <input name="password" type="password" placeholder="Optional for existing" />
                  </label>
                  <Button type="submit">Add / update member</Button>
                </form>

                {settingsData.services.length > 0 && (
                  <form
                    className="filters"
                    onSubmit={async e => {
                      e.preventDefault();
                      const fd = new FormData(e.currentTarget);
                      try {
                        await apiMutate(`/api/v1/projects/${settingsData.project}/grants`, "POST", {
                          email: String(fd.get("grant_email") || ""),
                          service: String(fd.get("grant_service") || ""),
                        });
                        setSettingsMsg("Service grant added.");
                        refresh(x => x + 1);
                      } catch (err) {
                        setSettingsErr((err as Error).message);
                      }
                    }}
                  >
                    <label>
                      Grant member email
                      <input name="grant_email" type="email" placeholder="dev@sre.local" required />
                    </label>
                    <label>
                      Service
                      <select name="grant_service">
                        {settingsData.services.map(s => (
                          <option key={s.service} value={s.service}>
                            {s.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <Button type="submit">Grant service access</Button>
                  </form>
                )}

                {members.length > 0 && (
                  <div className="scroll">
                    <table>
                      <thead>
                        <tr>
                          {["Email", "Role", "Actor ID"].map(x => (
                            <th key={x}>{x}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {members.map(m => (
                          <tr key={m.actor}>
                            <td>{m.email}</td>
                            <td>
                              <StatusBadge status={m.role} />
                            </td>
                            <td>
                              <code>{m.actor}</code>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </div>
        )}
          </PageTransition>
        </main>
      </div>
    </div>
  );
}
