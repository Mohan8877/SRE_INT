import React, { useState } from "react";
import { Span } from "../types";
import { Button, EmptyState, StatusBadge } from "./ui";

export function TraceWaterfall({
  spans,
  serviceName,
  onOpenTrace,
  onOpenSettings,
}: {
  spans: Span[];
  serviceName: string;
  onOpenTrace: (traceId: string) => void;
  onOpenSettings: () => void;
}) {
  const [selectedId, setSelectedId] = useState("");

  if (!spans.length) {
    return (
      <EmptyState
        message="No trace spans recorded for this service yet. Send OTLP traces to inspect parent and child span timing."
        actionLabel="Open Onboarding & Settings"
        onAction={onOpenSettings}
      />
    );
  }

  const recent = spans.slice(0, 12);
  const minStart = recent.reduce((acc, s) => {
    const st = BigInt(s.start_ns);
    return st < acc ? st : acc;
  }, BigInt(recent[0].start_ns));
  const maxEnd = recent.reduce((acc, s) => {
    const en = BigInt(s.start_ns) + BigInt(s.duration_ns);
    return en > acc ? en : acc;
  }, BigInt(recent[0].start_ns) + BigInt(recent[0].duration_ns));
  const totalSpan = Math.max(1, Number(maxEnd - minStart));

  const selected = recent.find(s => s.source_event_id === selectedId) || recent[0];

  return (
    <div className="panel" aria-label="Trace waterfall">
      <div style={{ display: "grid", gap: "0.3rem" }}>
        {recent.map(sp => {
          const startOff = Number(BigInt(sp.start_ns) - minStart);
          const dur = Math.max(1, Number(sp.duration_ns));
          const leftPct = Math.min(96, Math.max(0, (startOff / totalSpan) * 100));
          const widthPct = Math.max(2, Math.min(100 - leftPct, (dur / totalSpan) * 100));
          const isChild = Boolean(sp.parent_span_id);
          const isErr = sp.status_code === "ERROR";
          return (
            <button
              key={sp.source_event_id}
              type="button"
              className="waterfall-row"
              aria-pressed={selected?.source_event_id === sp.source_event_id}
              onClick={() => setSelectedId(sp.source_event_id)}
            >
              <span
                style={{
                  paddingLeft: isChild ? "1rem" : "0",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {isChild ? "↳ " : ""}
                {sp.name}
              </span>
              <span className="waterfall-track" aria-hidden="true">
                <span
                  className="waterfall-fill"
                  style={{
                    left: `${leftPct.toFixed(1)}%`,
                    width: `${widthPct.toFixed(1)}%`,
                    background: isErr ? "var(--critical)" : isChild ? "var(--secondary-accent)" : "var(--observed)",
                  }}
                />
              </span>
              <span className="tabular" style={{ textAlign: "right", fontSize: "0.82rem" }}>
                {(dur / 1_000_000).toFixed(2)} ms
              </span>
            </button>
          );
        })}
      </div>

      {selected && (
        <div className="tooltip-box" data-testid="waterfall-detail" style={{ marginTop: "0.85rem", alignItems: "center" }}>
          <span>
            <strong>Service:</strong> {serviceName}
          </span>
          <span>
            <strong>Operation:</strong> {selected.name} ({selected.kind})
          </span>
          <span>
            <strong>Duration:</strong> {(Number(selected.duration_ns) / 1_000_000).toFixed(2)} ms
          </span>
          <span>
            <StatusBadge status={selected.status_code === "ERROR" ? "critical" : "resolved"} label={selected.status_code} />
          </span>
          <Button type="button" variant="link" onClick={() => onOpenTrace(selected.trace_id)}>
            Open in Traces ({selected.trace_id.slice(0, 12)}…)
          </Button>
        </div>
      )}
    </div>
  );
}
