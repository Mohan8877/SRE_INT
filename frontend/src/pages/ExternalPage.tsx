import React from "react";
import { ChartPanel, EmptyState, StatusBadge } from "../components/ui";
import { ExternalData, Tab } from "../types";

function BarDistribution({
  title,
  items,
  color,
  emptyText,
}: {
  title: string;
  items: { label: string; count: number }[];
  color: string;
  emptyText: string;
}) {
  const maxVal = Math.max(1, ...items.map(i => i.count));
  return (
    <section className="panel" aria-label={title}>
      <h2 style={{ marginTop: 0 }}>{title}</h2>
      {!items.length ? (
        <p className="muted" style={{ marginBottom: 0 }}>{emptyText}</p>
      ) : (
        <div style={{ display: "grid", gap: "0.55rem" }}>
          {items.map(item => (
            <div
              key={item.label}
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(0, 10rem) minmax(0, 1fr) 3.5rem",
                gap: "0.6rem",
                alignItems: "center",
              }}
            >
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontSize: "0.86rem" }}>
                {item.label}
              </span>
              <div className="waterfall-track" aria-hidden="true">
                <div
                  className="waterfall-fill"
                  style={{
                    left: 0,
                    width: `${Math.max(4, (item.count / maxVal) * 100).toFixed(1)}%`,
                    background: color,
                  }}
                />
              </div>
              <span className="tabular" style={{ textAlign: "right", fontSize: "0.85rem" }}>
                {item.count}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function ExternalPage({
  data,
  onNavigateTab,
}: {
  data: ExternalData;
  onNavigateTab: (t: Tab) => void;
}) {
  const syncBadge =
    data.sync.status === "connected" ? "healthy" : data.sync.status === "stale" ? "ready" : "critical";
  const maxTrend = Math.max(1, ...data.activity_trend.map(p => p.count));

  return (
    <div className="home-stack" data-testid="external-feeds-view">
      <div className="cards" aria-label="External connector summary">
        <div className="card">
          <span>Connector status</span>
          <strong>
            <StatusBadge status={syncBadge} label={data.sync.status} />
          </strong>
          <span className="muted" style={{ fontSize: "0.82rem" }}>
            {data.sync.events_accepted} accepted events
          </span>
        </div>
        <div className="card">
          <span>Last synchronization</span>
          <strong style={{ fontSize: "0.95rem" }}>
            {data.sync.last_seen_at ? new Date(data.sync.last_seen_at).toISOString() : "Never"}
          </strong>
          <span className="muted" style={{ fontSize: "0.82rem" }}>
            {data.sync.last_signal_type ? `Signal: ${data.sync.last_signal_type}` : "Awaiting connector"}
          </span>
        </div>
        <div className="card">
          <span>Live event count</span>
          <strong className="tabular">{data.total_events}</strong>
          <span className="muted" style={{ fontSize: "0.82rem" }}>
            Recent ingested window
          </span>
        </div>
        <div className="card">
          <span>Events per minute</span>
          <strong className="tabular">{data.events_per_minute}</strong>
          <span className="muted" style={{ fontSize: "0.82rem" }}>
            Last 60 seconds
          </span>
        </div>
      </div>

      <section className="panel" aria-label="ML compatibility status">
        <div className="hyp-head">
          <strong>ML scoring compatibility</strong>
          <span className="badge">{data.ml_compatibility.status}</span>
        </div>
        <p className="muted" style={{ margin: "0.45rem 0 0" }}>
          {data.ml_compatibility.message}
        </p>
      </section>

      {data.total_events === 0 && !data.github_health && !data.external_incidents.length ? (
        <EmptyState
          message="No external connector events have arrived for this service yet. Issue a scoped integration key and start github_status.py."
          actionLabel="Open Onboarding & Settings"
          onAction={() => onNavigateTab("settings")}
        />
      ) : (
        <>
          <section aria-label="Activity trends" style={{ display: "block" }}>
            <h2 style={{ marginTop: 0 }}>Activity trends (events / minute UTC)</h2>
            {!data.activity_trend.length ? (
              <EmptyState message="No events recorded in the last 15 minutes." />
            ) : (
              <ChartPanel
                legend={
                  <span>
                    <span className="chart-dot" style={{ background: "var(--observed)" }} />
                    Ingested external events per minute
                  </span>
                }
              >
                <svg className="chart" viewBox="0 0 720 175" role="img" aria-label="External activity trend chart">
                  {[0, 0.5, 1].map(frac => {
                    const val = maxTrend * frac;
                    const y = 140 - frac * 116;
                    return (
                      <g key={frac}>
                        <line x1={48} y1={y} x2={704} y2={y} stroke="var(--border)" strokeWidth={1} />
                        <text x={42} y={y + 4} textAnchor="end" fill="var(--text-muted)" fontSize="11">
                          {val.toFixed(0)}
                        </text>
                      </g>
                    );
                  })}
                  {data.activity_trend.length > 1 && (
                    <path
                      className="chart-series-observed"
                      d={data.activity_trend
                        .map((pt, idx) => {
                          const x = 60 + (idx / Math.max(1, data.activity_trend.length - 1)) * 630;
                          const y = 140 - (pt.count / maxTrend) * 116;
                          return `${idx === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
                        })
                        .join(" ")}
                      fill="none"
                      stroke="var(--observed)"
                      strokeWidth={2.25}
                    />
                  )}
                  {data.activity_trend.map((pt, idx) => {
                    const x =
                      data.activity_trend.length === 1
                        ? 375
                        : 60 + (idx / (data.activity_trend.length - 1)) * 630;
                    const y = 140 - (pt.count / maxTrend) * 116;
                    return (
                      <g key={pt.bucket_utc}>
                        <circle className="chart-series-observed" cx={x} cy={y} r={4} fill="var(--observed)">
                          <title>{`${pt.bucket_utc} UTC: ${pt.count} events`}</title>
                        </circle>
                        {(idx === 0 || idx === data.activity_trend.length - 1) && (
                          <text x={x} y={162} textAnchor="middle" fill="var(--text-muted)" fontSize="10.5">
                            {pt.bucket_utc}Z
                          </text>
                        )}
                      </g>
                    );
                  })}
                </svg>
              </ChartPanel>
            )}
          </section>

          <BarDistribution
            title="Event distribution by type"
            items={data.by_type.map(x => ({ label: x.type, count: x.count }))}
            color="var(--observed)"
            emptyText="No typed events recorded yet."
          />

          {data.github_health && (
            <section className="panel" aria-label="External service health">
              <div className="hyp-head" style={{ marginBottom: "0.75rem" }}>
                <div>
                  <h2 style={{ margin: 0 }}>External service health (GitHub Status)</h2>
                  <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.86rem" }}>
                    {data.github_health.description} · Updated {data.github_health.updated_at || "—"}
                  </p>
                </div>
                <StatusBadge
                  status={data.github_health.indicator === "none" ? "healthy" : "open"}
                  label={data.github_health.indicator === "none" ? "operational" : data.github_health.indicator}
                />
              </div>
              {data.github_health.components.length > 0 && (
                <div className="scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Component</th>
                        <th>Status</th>
                        <th>Updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.github_health.components.map(c => (
                        <tr key={c.id || c.name}>
                          <td>{c.name}</td>
                          <td>
                            <StatusBadge status={c.status === "operational" ? "healthy" : "open"} label={c.status} />
                          </td>
                          <td>{c.updated_at || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          <section aria-label="Latest external incidents" style={{ display: "block" }}>
            <h2 style={{ marginTop: 0 }}>Latest external provider incidents</h2>
            {!data.external_incidents.length ? (
              <EmptyState message="No external provider incidents recorded in this service yet." />
            ) : (
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Origin</th>
                      <th>Status</th>
                      <th>Impact</th>
                      <th>Incident</th>
                      <th>Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.external_incidents.map(inc => (
                      <tr key={inc.incident_id}>
                        <td>
                          <span className="badge">External · {inc.provider}</span>
                        </td>
                        <td>
                          <StatusBadge
                            status={inc.status === "resolved" || inc.status === "postmortem" ? "resolved" : "open"}
                            label={inc.status}
                          />
                        </td>
                        <td>{inc.impact}</td>
                        <td>
                          <strong>{inc.name}</strong>
                          {inc.update_body && (
                            <div className="muted" style={{ fontSize: "0.82rem", marginTop: "0.2rem" }}>
                              {inc.update_body}
                            </div>
                          )}
                        </td>
                        <td>{inc.updated_at || inc.created_at || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
