import React, { useEffect, useRef } from "react";
import { Tab } from "../types";
import {
  AboutIcon,
  CollapseIcon,
  DeploymentsIcon,
  ExternalIcon,
  ForecastsIcon,
  HealthIcon,
  HomeIcon,
  IncidentsIcon,
  LogsIcon,
  MetricsIcon,
  SettingsIcon,
  SignOutIcon,
  TracesIcon,
} from "./Icons";
import { Button } from "./ui";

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
  { id: "external", label: "External Feeds" },
];

const TAB_ICONS: Record<Tab, React.ComponentType<{ size?: number }>> = {
  home: HomeIcon,
  forecasts: ForecastsIcon,
  incidents: IncidentsIcon,
  logs: LogsIcon,
  metrics: MetricsIcon,
  traces: TracesIcon,
  deployments: DeploymentsIcon,
  health: HealthIcon,
  external: ExternalIcon,
  about: AboutIcon,
  settings: SettingsIcon,
};

function NavButton({
  id,
  label,
  active,
  collapsed,
  onSelect,
}: {
  id: Tab;
  label: string;
  active: boolean;
  collapsed: boolean;
  onSelect: (t: Tab) => void;
}) {
  const Icon = TAB_ICONS[id];
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      aria-current={active ? "page" : undefined}
      aria-label={label}
      data-tooltip={collapsed ? label : undefined}
      className={`sidebar-item${active ? " active" : ""}`}
      onClick={() => onSelect(id)}
    >
      <span className="sidebar-icon" aria-hidden="true">
        <Icon />
      </span>
      <span className="sidebar-text">{label}</span>
    </button>
  );
}

function SidebarContent({
  tab,
  onSelect,
  email,
  role,
  onLogout,
  traceFilter,
  onClearTraceFilter,
  collapsed = false,
  onToggleCollapse,
}: {
  tab: Tab;
  onSelect: (t: Tab) => void;
  email?: string;
  role: string;
  onLogout: () => void;
  traceFilter: string;
  onClearTraceFilter: () => void;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}) {
  return (
    <>
      <div>
        <strong
          className="wordmark"
          title="SRE Intelligence"
          style={{ display: "block", padding: collapsed ? "0.2rem 0" : "0.2rem 0.6rem", textAlign: collapsed ? "center" : "left" }}
        >
          {collapsed ? "SRE" : "SRE Intelligence"}
        </strong>

        <nav aria-label="Primary navigation" role="tablist">
          <div className="sidebar-group">
            {!collapsed && <span className="sidebar-label">Main</span>}
            {MAIN_ITEMS.map(item => (
              <NavButton
                key={item.id}
                id={item.id}
                label={item.label}
                active={tab === item.id}
                collapsed={collapsed}
                onSelect={onSelect}
              />
            ))}
          </div>

          <div className="sidebar-group">
            {!collapsed && <span className="sidebar-label">Telemetry</span>}
            {TELEMETRY_ITEMS.map(item => (
              <NavButton
                key={item.id}
                id={item.id}
                label={item.label}
                active={tab === item.id}
                collapsed={collapsed}
                onSelect={onSelect}
              />
            ))}
          </div>

          {traceFilter && !collapsed && (
            <div className="sidebar-group">
              <button type="button" className="sidebar-item" onClick={onClearTraceFilter}>
                <span className="sidebar-text">Clear trace filter ({traceFilter.slice(0, 8)}…)</span>
              </button>
            </div>
          )}
        </nav>
      </div>

      <div className="sidebar-footer">
        <NavButton
          id="about"
          label="About & How to use"
          active={tab === "about"}
          collapsed={collapsed}
          onSelect={onSelect}
        />
        <NavButton
          id="settings"
          label="Onboarding & Settings"
          active={tab === "settings"}
          collapsed={collapsed}
          onSelect={onSelect}
        />
        {!collapsed && (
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
        )}
        <div className="sidebar-footer-actions">
          <button
            type="button"
            className="sidebar-item"
            aria-label="Sign out"
            data-tooltip={collapsed ? "Sign out" : undefined}
            onClick={onLogout}
          >
            <span className="sidebar-icon" aria-hidden="true">
              <SignOutIcon />
            </span>
            <span className="sidebar-text">Sign out</span>
          </button>
          {onToggleCollapse && (
            <button
              type="button"
              className="sidebar-collapse-btn"
              data-testid="sidebar-collapse-toggle"
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!collapsed}
              data-tooltip={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              onClick={onToggleCollapse}
            >
              <CollapseIcon size={18} />
            </button>
          )}
        </div>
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
  collapsed = false,
  onToggleCollapse,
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
  collapsed?: boolean;
  onToggleCollapse?: () => void;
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
      <aside className={`sidebar${collapsed ? " is-collapsed" : ""}`} aria-label="Sidebar">
        <SidebarContent
          tab={tab}
          onSelect={onSelect}
          email={email}
          role={role}
          onLogout={onLogout}
          traceFilter={traceFilter}
          onClearTraceFilter={onClearTraceFilter}
          collapsed={collapsed}
          onToggleCollapse={onToggleCollapse}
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
