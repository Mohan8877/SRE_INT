import React from "react";
import balticDatacenterUrl from "../assets/real-baltic-datacenter.webp";
import { ForecastCharts } from "../components/ForecastCharts";
import { TraceWaterfall } from "../components/TraceWaterfall";
import { Button, EmptyState, IncidentRow, StatusBadge } from "../components/ui";
import { fmtNs, Forecast, ForecastReadiness, Health, IncidentSummary, Service, Span, Tab } from "../types";

export function HomePage({
  active,
  health,
  forecasts,
  forecastReadiness,
  hoveredForecast,
  onHoverForecast,
  spans,
  incidents,
  services,
  onInspectIncident,
  onOpenTrace,
  onNavigateTab,
}: {
  active?: Service;
  health: Health | null;
  forecasts: Forecast[];
  forecastReadiness: ForecastReadiness[];
  hoveredForecast: Forecast | null;
  onHoverForecast: (f: Forecast | null) => void;
  spans: Span[];
  incidents: IncidentSummary[];
  services: Service[];
  onInspectIncident: (id: string) => void;
  onOpenTrace: (traceId: string) => void;
  onNavigateTab: (t: Tab) => void;
}) {
  const serviceName = (id: string) => services.find(s => s.service === id)?.name || id;
  const openIncidents = incidents.filter(i => i.status === "open");
  const latestForecast = forecasts[0];
  const latestIntegration = health?.integrations
    ?.map(i => i.last_seen_at)
    .filter(Boolean)
    .sort()
    .pop();

  const freshness = latestForecast
    ? `${fmtNs(latestForecast.target_bucket_ns)}`
    : latestIntegration
      ? `${new Date(latestIntegration).toISOString()}`
      : "No telemetry received yet";

  const readinessState = forecastReadiness[0]?.state;
  const isStale = Boolean(
    latestIntegration && Date.now() - new Date(latestIntegration).getTime() > 5 * 60 * 1000
  );
  const summaryState = !health || (!latestForecast && !latestIntegration)
    ? "empty"
    : readinessState === "warming_up"
      ? "warming-up"
      : isStale
        ? "stale"
        : health.status;

  return (
    <div className="home-stack">
      <section className="home-overview-panel" aria-label="Active service overview">
        <div className="home-overview-copy">
          <div className="home-scope-line">
            <span className="badge">{active ? `${active.organization} · ${active.name}` : "Workspace overview"}</span>
            <StatusBadge
              status={openIncidents.length > 0 ? "open" : summaryState === "ok" || summaryState === "healthy" ? "healthy" : "ready"}
              label={openIncidents.length > 0 ? `${openIncidents.length} open` : summaryState}
            />
          </div>
          <h2 className="home-overview-title">
            {active ? `Monitor ${active.name}` : "Observability overview"}
          </h2>
          <p className="muted" style={{ margin: "0 0 1.1rem", maxWidth: "34rem" }}>
            Track 2-second latency forecasts, inspect structured service logs, trace slow downstream spans, and review incident evidence from one scope.
          </p>
          <div className="hero-actions">
            <Button type="button" onClick={() => onNavigateTab("logs")}>
              Explore logs
            </Button>
            <Button type="button" variant="secondary" onClick={() => onNavigateTab("forecasts")}>
              View forecasts
            </Button>
          </div>
        </div>
        <div className="home-overview-media" aria-hidden="true">
          <img src={balticDatacenterUrl} alt="" className="home-overview-img" />
          <div className="home-film-grain" />
          <div className="home-overview-scrim" />
        </div>
      </section>

      <div className="cards" aria-label="Service summary">
        <div className="card">
          <span>Service health</span>
          <strong>
            <StatusBadge
              status={openIncidents.length > 0 ? "open" : summaryState === "ok" || summaryState === "healthy" ? "healthy" : "ready"}
              label={summaryState}
            />
          </strong>
          <span className="muted" style={{ fontSize: "0.84rem" }}>
            {active ? active.name : "No service selected"}
            {readinessState === "warming_up" ? " · warming up" : ""}
          </span>
        </div>
        <div className="card">
          <span>Open incidents</span>
          <strong style={{ color: openIncidents.length ? "var(--critical-text)" : "var(--aurora)" }}>
            {openIncidents.length}
          </strong>
          <span className="muted" style={{ fontSize: "0.84rem" }}>
            {incidents.length} total in project
          </span>
        </div>
        <div className="card">
          <span>Last telemetry / forecast</span>
          <strong style={{ fontSize: "0.98rem" }}>{freshness}</strong>
          <span className="muted" style={{ fontSize: "0.84rem" }}>
            {latestForecast ? "Latest forecast target" : latestIntegration ? "Latest integration heartbeat" : "Awaiting data"}
          </span>
        </div>
        <div className="card">
          <span>Persisted volume (15m)</span>
          <strong>{health ? `${health.counts.logs} logs · ${health.counts.metrics} metrics` : "—"}</strong>
          <span className="muted" style={{ fontSize: "0.84rem" }}>
            {health ? `${health.counts.spans} spans · ${health.counts.deployments} deploys` : "Awaiting health check"}
          </span>
        </div>
      </div>

      <section aria-label="Main latency graph">
        <div className="hyp-head" style={{ marginBottom: "0.5rem" }}>
          <h2 style={{ margin: 0 }}>Live latency forecast</h2>
          <button type="button" className="link" onClick={() => onNavigateTab("forecasts")}>
            Open full Forecasts view
          </button>
        </div>
        {forecasts.length > 0 ? (
          <ForecastCharts
            forecasts={forecasts}
            hovered={hoveredForecast}
            onHover={onHoverForecast}
            showRequestChart={false}
          />
        ) : (
          <EmptyState
            message={
              forecastReadiness.length > 0
                ? `${forecastReadiness[0].message} (${forecastReadiness[0].consecutive_buckets}/${forecastReadiness[0].required_buckets} buckets)`
                : "No latency forecasts have been issued for this service yet. Connect an integration key and stream 5 consecutive 2-second metric buckets for orders-api."
            }
            actionLabel="Open Onboarding & Settings"
            onAction={() => onNavigateTab("settings")}
          />
        )}
      </section>

      <div className="home-split">
        <section aria-label="Incident queue">
          <div className="hyp-head" style={{ marginBottom: "0.5rem" }}>
            <h2 style={{ margin: 0 }}>Incident queue</h2>
            <button type="button" className="link" onClick={() => onNavigateTab("incidents")}>
              Open Incident Center
            </button>
          </div>
          {!incidents.length ? (
            <EmptyState
              message="No incidents recorded in this project yet."
              actionLabel="Check Health & backlog"
              onAction={() => onNavigateTab("health")}
            />
          ) : (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {["Status", "Service", "Title", "Opened (UTC)", "Env", "Resolved", "Action"].map(x => (
                      <th key={x}>{x}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {incidents.slice(0, 6).map(inc => (
                    <IncidentRow
                      key={inc.id}
                      inc={inc}
                      serviceLabel={serviceName(inc.service)}
                      onInspect={onInspectIncident}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section aria-label="Recent trace waterfall">
          <div className="hyp-head" style={{ marginBottom: "0.5rem" }}>
            <h2 style={{ margin: 0 }}>Trace waterfall</h2>
            <button type="button" className="link" onClick={() => onNavigateTab("traces")}>
              Open Traces view
            </button>
          </div>
          <TraceWaterfall
            spans={spans}
            serviceName={active?.name || "service"}
            onOpenTrace={onOpenTrace}
            onOpenSettings={() => onNavigateTab("settings")}
          />
        </section>
      </div>
    </div>
  );
}
