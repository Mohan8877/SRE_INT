import React, { useEffect, useRef } from "react";
import { Tab } from "../types";
import { Button, StatusBadge } from "./ui";

const MAIN_ITEMS: { id: Tab; label: string }[] = [
  { id: "home", label: "Home" },
  { id: "forecasts", label: "Forecasts" },
  { id: "incidents", label: "Incidents" },
];

const TELEMETRY_ITEMS: { id: Tab; label: string }[] = [
  { id: "logs", label: "Logs" },
  { id: "metrics", label: "Metrics" },
  { id: "traces", label: "Traces" },
  { id: "deployments", label: "Deployments" },
  { id: "health", label: "Health" },
];

function SidebarContent({
  tab,
  onSelect,
  email,
  role,
  onLogout,
  traceFilter,
  onClearTraceFilter,
}: {
  tab: Tab;
  onSelect: (t: Tab) => void;
  email?: string;
  role: string;
  onLogout: () => void;
  traceFilter: string;
  onClearTraceFilter: () => void;
}) {
  return (
    <>
      <div>
        <strong className="wordmark" style={{ display: "block", padding: "0.2rem 0.6rem" }}>
          SRE Intelligence
        </strong>

        <nav aria-label="Primary navigation" role="tablist">
          <div className="sidebar-group">
            <span className="sidebar-label">Main</span>
            {MAIN_ITEMS.map(item => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={tab === item.id}
                className={`sidebar-item ${tab === item.id ? "active" : ""}`}
                onClick={() => onSelect(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>

          <div className="sidebar-group">
            <span className="sidebar-label">Telemetry</span>
            {TELEMETRY_ITEMS.map(item => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={tab === item.id}
                className={`sidebar-item ${tab === item.id ? "active" : ""}`}
                onClick={() => onSelect(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>

          {traceFilter && (
            <div className="sidebar-group">
              <button type="button" className="sidebar-item" onClick={onClearTraceFilter}>
                Clear trace filter ({traceFilter.slice(0, 8)}…)
              </button>
            </div>
          )}
        </nav>
      </div>

      <div className="sidebar-footer">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "settings"}
          className={`sidebar-item ${tab === "settings" ? "active" : ""}`}
          onClick={() => onSelect("settings")}
        >
          Onboarding &amp; Settings
        </button>
        <div style={{ padding: "0.25rem 0.6rem", display: "grid", gap: "0.35rem" }}>
          {email && (
            <span className="muted" style={{ fontSize: "0.8rem", wordBreak: "break-all" }}>
              {email}
            </span>
          )}
          <div>
            <span className="badge" data-testid="active-role">
              {role}
            </span>
          </div>
        </div>
        <Button type="button" variant="secondary" onClick={onLogout}>
          Sign out
        </Button>
      </div>
    </>
  );
}

export function Sidebar({
  tab,
  onSelect,
  email,
  role,
  onLogout,
  traceFilter,
  onClearTraceFilter,
  drawerOpen,
  onCloseDrawer,
  returnFocusRef,
}: {
  tab: Tab;
  onSelect: (t: Tab) => void;
  email?: string;
  role: string;
  onLogout: () => void;
  traceFilter: string;
  onClearTraceFilter: () => void;
  drawerOpen: boolean;
  onCloseDrawer: () => void;
  returnFocusRef: React.RefObject<HTMLButtonElement | null>;
}) {
  const closeBtnRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!drawerOpen) return;
    closeBtnRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseDrawer();
        returnFocusRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerOpen, onCloseDrawer, returnFocusRef]);

  const handleClose = () => {
    onCloseDrawer();
    window.setTimeout(() => returnFocusRef.current?.focus(), 0);
  };

  return (
    <>
      <aside className="sidebar" aria-label="Sidebar">
        <SidebarContent
          tab={tab}
          onSelect={onSelect}
          email={email}
          role={role}
          onLogout={onLogout}
          traceFilter={traceFilter}
          onClearTraceFilter={onClearTraceFilter}
        />
      </aside>

      {drawerOpen && (
        <div
          className="drawer-backdrop"
          onClick={e => {
            if (e.target === e.currentTarget) handleClose();
          }}
        >
          <div className="drawer-panel" role="dialog" aria-modal="true" aria-label="Navigation menu">
            <div>
              <div className="hyp-head" style={{ marginBottom: "0.75rem" }}>
                <span className="muted" style={{ fontSize: "0.84rem" }}>
                  Navigation
                </span>
                <Button ref={closeBtnRef} type="button" variant="secondary" onClick={handleClose}>
                  Close
                </Button>
              </div>
              <SidebarContent
                tab={tab}
                onSelect={t => {
                  onSelect(t);
                  onCloseDrawer();
                }}
                email={email}
                role={role}
                onLogout={onLogout}
                traceFilter={traceFilter}
                onClearTraceFilter={onClearTraceFilter}
              />
            </div>
          </div>
        </div>
      )}
    </>
  );
}
