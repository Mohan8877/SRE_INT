import React from "react";
import { fmtNs, Forecast } from "../types";
import { ChartPanel } from "./ui";

export function ForecastCharts({
  forecasts,
  hovered,
  onHover,
  showRequestChart = true,
}: {
  forecasts: Forecast[];
  hovered: Forecast | null;
  onHover: (f: Forecast | null) => void;
  showRequestChart?: boolean;
}) {
  const sorted = Array.from(
    new Map(
      [...forecasts]
        .sort((a, b) => (BigInt(a.target_bucket_ns) < BigInt(b.target_bucket_ns) ? -1 : 1))
        .map(f => [f.target_bucket_ns, f])
    ).values()
  );
  if (!sorted.length) return null;

  const BUCKET = 2_000_000_000n;
  const minNs = BigInt(sorted[0].target_bucket_ns);
  const maxNs = BigInt(sorted[sorted.length - 1].target_bucket_ns);
  const spanS = Math.max(2, Number(maxNs - minNs) / 1e9);

  const W = 760;
  const H_LAT = 260;
  const H_REQ = 155;
  const PAD_L = 56;
  const PAD_R = 16;
  const PAD_T = 16;
  const PAD_B = 28;
  const plotW = W - PAD_L - PAD_R;
  const plotLatH = H_LAT - PAD_T - PAD_B;
  const plotReqH = H_REQ - PAD_T - PAD_B;

  const xOf = (ns: string) => {
    const t = Number(BigInt(ns) - minNs) / 1e9;
    return PAD_L + (t / spanS) * plotW;
  };

  const maxLat =
    Math.max(
      10,
      ...sorted.flatMap(f => [
        f.forecast_latency_mean_ms,
        f.pi90_upper_ms,
        f.actual_latency_mean_ms ?? 0,
      ])
    ) * 1.1;
  const yLat = (v: number) => PAD_T + plotLatH - (Math.max(0, v) / maxLat) * plotLatH;

  const maxReq =
    Math.max(
      1,
      ...sorted.flatMap(f => [f.forecast_request_count, f.actual_request_count ?? 0])
    ) * 1.2;
  const yReq = (v: number) => PAD_T + plotReqH - (Math.max(0, v) / maxReq) * plotReqH;

  const fcSegments: Forecast[][] = [];
  for (const f of sorted) {
    const cur = fcSegments[fcSegments.length - 1];
    if (!cur || BigInt(f.target_bucket_ns) - BigInt(cur[cur.length - 1].target_bucket_ns) !== BUCKET) {
      fcSegments.push([f]);
    } else {
      cur.push(f);
    }
  }

  const obsSegments: Forecast[][] = [];
  for (const f of sorted) {
    if (f.actual_latency_mean_ms === null) continue;
    const cur = obsSegments[obsSegments.length - 1];
    if (!cur || BigInt(f.target_bucket_ns) - BigInt(cur[cur.length - 1].target_bucket_ns) !== BUCKET) {
      obsSegments.push([f]);
    } else {
      cur.push(f);
    }
  }

  const linePath = (pts: { x: number; y: number }[]) =>
    pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");

  const activePoint =
    hovered && sorted.some(f => f.target_bucket_ns === hovered.target_bucket_ns)
      ? hovered
      : sorted[sorted.length - 1];

  return (
    <>
      <ChartPanel
        legend={
          <>
            <span>
              <span className="chart-dot" style={{ background: "var(--observed)" }} />
              Observed Mean Latency (ms, solid)
            </span>
            <span>
              <span className="chart-dot" style={{ background: "var(--forecast)" }} />
              GRU Latency Forecast (ms, dashed)
            </span>
            <span>
              <span
                className="chart-dot"
                style={{ background: "var(--forecast-band)", border: "1px solid var(--forecast)" }}
              />
              90% Prediction Interval (ms)
            </span>
          </>
        }
      >
        <svg className="chart" viewBox={`0 0 ${W} ${H_LAT}`} role="img" aria-label="Latency forecast chart">
          {[0, 0.5, 1].map(frac => {
            const val = maxLat * frac;
            const y = yLat(val);
            return (
              <g key={frac}>
                <line x1={PAD_L} y1={y} x2={W - PAD_R} y2={y} stroke="var(--border)" strokeWidth={1} />
                <text x={PAD_L - 6} y={y + 4} textAnchor="end" fill="var(--text-muted)" fontSize="11">
                  {val.toFixed(0)} ms
                </text>
              </g>
            );
          })}
          {fcSegments.map((seg, idx) => {
            if (seg.length === 1) {
              const f = seg[0];
              const cx = xOf(f.target_bucket_ns);
              const yTop = yLat(f.pi90_upper_ms);
              const yBot = yLat(f.pi90_lower_ms);
              return (
                <rect
                  key={`band-${idx}`}
                  data-testid="pi90-band"
                  x={cx - 4}
                  y={yTop}
                  width={8}
                  height={Math.max(2, yBot - yTop)}
                  fill="var(--forecast-band)"
                />
              );
            }
            const upper = seg.map(f => `${xOf(f.target_bucket_ns).toFixed(1)},${yLat(f.pi90_upper_ms).toFixed(1)}`);
            const lower = [...seg]
              .reverse()
              .map(f => `${xOf(f.target_bucket_ns).toFixed(1)},${yLat(f.pi90_lower_ms).toFixed(1)}`);
            return (
              <polygon
                key={`band-${idx}`}
                data-testid="pi90-band"
                points={[...upper, ...lower].join(" ")}
                fill="var(--forecast-band)"
              />
            );
          })}
          {fcSegments.map((seg, idx) =>
            seg.length > 1 ? (
              <path
                key={`fc-${idx}`}
                className="chart-series-forecast"
                d={linePath(seg.map(f => ({ x: xOf(f.target_bucket_ns), y: yLat(f.forecast_latency_mean_ms) })))}
                fill="none"
                stroke="var(--forecast)"
                strokeWidth={2}
                strokeDasharray="6 4"
              />
            ) : null
          )}
          {obsSegments.map((seg, idx) =>
            seg.length > 1 ? (
              <path
                key={`obs-${idx}`}
                className="chart-series-observed"
                d={linePath(seg.map(f => ({ x: xOf(f.target_bucket_ns), y: yLat(f.actual_latency_mean_ms!) })))}
                fill="none"
                stroke="var(--observed)"
                strokeWidth={2.25}
              />
            ) : null
          )}
          {sorted.map(f => {
            const cx = xOf(f.target_bucket_ns);
            const cyFc = yLat(f.forecast_latency_mean_ms);
            const tip = `Target: ${fmtNs(f.target_bucket_ns)} | Issued: ${new Date(f.issued_at).toISOString()} | Forecast: ${f.forecast_latency_mean_ms.toFixed(2)} ms | 90% PI: [${f.pi90_lower_ms.toFixed(2)}, ${f.pi90_upper_ms.toFixed(2)}] ms | Observed: ${f.actual_latency_mean_ms !== null ? f.actual_latency_mean_ms.toFixed(2) + " ms" : "Pending"}`;
            return (
              <g key={f.target_bucket_ns}>
                <circle
                  className="chart-series-forecast"
                  data-testid="forecast-point"
                  data-target={f.target_bucket_ns}
                  data-status={f.status}
                  cx={cx}
                  cy={cyFc}
                  r={4.5}
                  fill="var(--forecast)"
                  tabIndex={0}
                  onMouseEnter={() => onHover(f)}
                  onFocus={() => onHover(f)}
                >
                  <title>{tip}</title>
                </circle>
                {f.actual_latency_mean_ms !== null && (
                  <circle
                    className="chart-series-observed"
                    data-testid="observed-point"
                    data-target={f.target_bucket_ns}
                    cx={cx}
                    cy={yLat(f.actual_latency_mean_ms)}
                    r={4}
                    fill="var(--observed)"
                    onMouseEnter={() => onHover(f)}
                  >
                    <title>{tip}</title>
                  </circle>
                )}
              </g>
            );
          })}
          <text x={PAD_L} y={H_LAT - 6} fill="var(--text-muted)" fontSize="11">
            {fmtNs(sorted[0].target_bucket_ns).slice(11, 19)}Z
          </text>
          <text x={W - PAD_R} y={H_LAT - 6} textAnchor="end" fill="var(--text-muted)" fontSize="11">
            {fmtNs(sorted[sorted.length - 1].target_bucket_ns).slice(11, 19)}Z
          </text>
        </svg>
        <div className="tooltip-box" data-testid="forecast-tooltip">
          <span>
            <strong>Target:</strong> {fmtNs(activePoint.target_bucket_ns)}
          </span>
          <span>
            <strong>Issued:</strong> {new Date(activePoint.issued_at).toISOString()}
          </span>
          <span>
            <strong style={{ color: "var(--forecast)" }}>Forecast:</strong> {activePoint.forecast_latency_mean_ms.toFixed(2)} ms
          </span>
          <span>
            <strong style={{ color: "var(--forecast)" }}>90% PI:</strong> [{activePoint.pi90_lower_ms.toFixed(2)}, {activePoint.pi90_upper_ms.toFixed(2)}] ms
          </span>
          <span>
            <strong style={{ color: "var(--observed)" }}>Observed:</strong>{" "}
            {activePoint.actual_latency_mean_ms !== null
              ? `${activePoint.actual_latency_mean_ms.toFixed(2)} ms`
              : "Pending"}
          </span>
        </div>
      </ChartPanel>

      {showRequestChart && (
        <ChartPanel
          legend={
            <>
              <span>
                <span className="chart-dot" style={{ background: "var(--observed)" }} />
                Observed Request Count (req/bucket, solid)
              </span>
              <span>
                <span className="chart-dot" style={{ background: "var(--forecast)" }} />
                Persistence Request Forecast (req/bucket, dashed)
              </span>
            </>
          }
        >
          <svg className="chart" viewBox={`0 0 ${W} ${H_REQ}`} role="img" aria-label="Request count chart">
            {[0, 0.5, 1].map(frac => {
              const val = maxReq * frac;
              const y = yReq(val);
              return (
                <g key={frac}>
                  <line x1={PAD_L} y1={y} x2={W - PAD_R} y2={y} stroke="var(--border)" strokeWidth={1} />
                  <text x={PAD_L - 6} y={y + 4} textAnchor="end" fill="var(--text-muted)" fontSize="11">
                    {val.toFixed(1)} req/bucket
                  </text>
                </g>
              );
            })}
            {fcSegments.map((seg, idx) =>
              seg.length > 1 ? (
                <path
                  key={`req-fc-${idx}`}
                  className="chart-series-forecast"
                  d={linePath(seg.map(f => ({ x: xOf(f.target_bucket_ns), y: yReq(f.forecast_request_count) })))}
                  fill="none"
                  stroke="var(--forecast)"
                  strokeWidth={2}
                  strokeDasharray="6 4"
                />
              ) : null
            )}
            {obsSegments.map((seg, idx) =>
              seg.length > 1 ? (
                <path
                  key={`req-obs-${idx}`}
                  className="chart-series-observed"
                  d={linePath(seg.map(f => ({ x: xOf(f.target_bucket_ns), y: yReq(f.actual_request_count ?? 0) })))}
                  fill="none"
                  stroke="var(--observed)"
                  strokeWidth={2}
                />
              ) : null
            )}
            {sorted.map(f => (
              <g key={`req-${f.target_bucket_ns}`}>
                <circle className="chart-series-forecast" cx={xOf(f.target_bucket_ns)} cy={yReq(f.forecast_request_count)} r={4} fill="var(--forecast)" />
                {f.actual_request_count !== null && (
                  <circle className="chart-series-observed" cx={xOf(f.target_bucket_ns)} cy={yReq(f.actual_request_count)} r={3.5} fill="var(--observed)" />
                )}
              </g>
            ))}
            <text x={PAD_L} y={H_REQ - 6} fill="var(--text-muted)" fontSize="11">
              {fmtNs(sorted[0].target_bucket_ns).slice(11, 19)}Z
            </text>
            <text x={W - PAD_R} y={H_REQ - 6} textAnchor="end" fill="var(--text-muted)" fontSize="11">
              {fmtNs(sorted[sorted.length - 1].target_bucket_ns).slice(11, 19)}Z
            </text>
          </svg>
        </ChartPanel>
      )}
    </>
  );
}
