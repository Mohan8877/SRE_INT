import React, { ReactNode, useState } from "react";
import { fmtNs, IncidentSummary, MeInfo, Service, Tab } from "../types";

export const Button = React.forwardRef<
  HTMLButtonElement,
  React.ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: "primary" | "secondary" | "danger" | "link";
  }
>(function Button({ variant = "primary", className = "", children, ...rest }, ref) {
  const cls = variant === "primary" ? "" : variant;
  return (
    <button ref={ref} className={`${cls} ${className}`.trim()} {...rest}>
      {children}
    </button>
  );
});

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  return <span className={`badge ${status}`}>{label ?? status}</span>;
}

export function FormField({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label>
      <span>{label}</span>
      {children}
      {hint && <span className="muted" style={{ fontSize: "0.82rem" }}>{hint}</span>}
    </label>
  );
}

export function EmptyState({
  message,
  actionLabel,
  onAction,
}: {
  message: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div className="panel" role="status">
      <p className="muted" style={{ margin: 0 }}>{message}</p>
      {actionLabel && onAction && (
        <p style={{ margin: "0.75rem 0 0" }}>
          <Button type="button" variant="secondary" onClick={onAction}>
            {actionLabel}
          </Button>
        </p>
      )}
    </div>
  );
}

export function ChartPanel({
  title,
  legend,
  children,
}: {
  title?: string;
  legend: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="chart-wrap">
      {title && <h3 style={{ marginTop: 0 }}>{title}</h3>}
      <div className="chart-legend">{legend}</div>
      {children}
    </div>
  );
}

export function AppShell({
  headerRight,
  onLogoClick,
  shellClass = "",
  children,
}: {
  headerRight?: ReactNode;
  onLogoClick?: () => void;
  shellClass?: string;
  children: ReactNode;
}) {
  return (
    <div className={shellClass}>
      <header className="app-header">
        {onLogoClick ? (
          <a
            href="/"
            className="wordmark"
            onClick={e => {
              e.preventDefault();
              onLogoClick();
            }}
          >
            SRE Intelligence
          </a>
        ) : (
          <strong className="wordmark">SRE Intelligence</strong>
        )}
        {headerRight && <div className="header-nav">{headerRight}</div>}
      </header>
      {children}
    </div>
  );
}

export function ScopeSelector({
  me,
  active,
  activeProject,
  projectServices,
  serviceId,
  environments = [],
  environment = "",
  onSwitchProject,
  onSwitchService,
  onSwitchEnvironment,
}: {
  me: MeInfo | null;
  active?: Service;
  activeProject?: { org: string; organization: string; project: string; name: string; role: string };
  projectServices: Service[];
  serviceId: string;
  environments?: string[];
  environment?: string;
  onSwitchProject: (projId: string) => void;
  onSwitchService: (svcId: string) => void;
  onSwitchEnvironment?: (env: string) => void;
}) {
  return (
    <div className="scope-bar" data-testid="active-scope">
      <span>
        {activeProject?.organization || active?.organization || "Workspace"} /{" "}
        <strong>{activeProject?.name || "Default Project"}</strong>
        {active ? ` / ${active.name}` : ""}
      </span>
      <div className="scope-controls">
        {me && me.projects.length > 0 && (
          <label>
            Project
            <select
              aria-label="Project"
              value={activeProject?.project || ""}
              onChange={e => onSwitchProject(e.target.value)}
            >
              {me.projects.map(p => (
                <option key={p.project} value={p.project}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {projectServices.length > 0 && (
          <label>
            Service
            <select
              aria-label="Service"
              value={serviceId}
              onChange={e => onSwitchService(e.target.value)}
            >
              {projectServices.map(s => (
                <option key={s.service} value={s.service}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {onSwitchEnvironment && (
          <label>
            Environment
            <select
              aria-label="Environment"
              value={environment}
              onChange={e => onSwitchEnvironment(e.target.value)}
            >
              <option value="">All environments</option>
              {environments.map(env => (
                <option key={env} value={env}>
                  {env.slice(0, 8)}…
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
    </div>
  );
}

const TAB_LABELS: { id: Tab; label: string }[] = [
  { id: "home", label: "Home" },
  { id: "logs", label: "Logs" },
  { id: "metrics", label: "Metrics" },
  { id: "forecasts", label: "Forecasts" },
  { id: "traces", label: "Traces" },
  { id: "deployments", label: "Deployments" },
  { id: "health", label: "Health" },
  { id: "incidents", label: "Incidents" },
  { id: "settings", label: "Onboarding & Settings" },
];

export function NavTabs({
  tab,
  onSelect,
  traceFilter,
  onClearTraceFilter,
}: {
  tab: Tab;
  onSelect: (t: Tab) => void;
  traceFilter: string;
  onClearTraceFilter: () => void;
}) {
  const [navOpen, setNavOpen] = useState(false);
  const activeLabel = TAB_LABELS.find(t => t.id === tab)?.label || tab;
  return (
    <>
      <button
        type="button"
        className="secondary nav-toggle"
        aria-expanded={navOpen}
        onClick={() => setNavOpen(v => !v)}
      >
        {navOpen ? "Hide navigation" : `Menu: ${activeLabel}`}
      </button>
      <div className={`tabs ${navOpen ? "" : "collapsed-mobile"}`} role="tablist">
        {TAB_LABELS.map(t => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            className={`tab ${tab === t.id ? "active" : ""}`}
            onClick={() => {
              onSelect(t.id);
              setNavOpen(false);
            }}
          >
            {t.label}
          </button>
        ))}
        {traceFilter && (
          <button type="button" className="tab" onClick={onClearTraceFilter}>
            Clear trace filter ({traceFilter.slice(0, 8)}…)
          </button>
        )}
      </div>
    </>
  );
}

export function IncidentRow({
  inc,
  serviceLabel,
  onInspect,
}: {
  inc: IncidentSummary;
  serviceLabel: string;
  onInspect: (id: string) => void;
}) {
  return (
    <tr>
      <td>
        <StatusBadge status={inc.status} />
      </td>
      <td>{serviceLabel}</td>
      <td>{inc.title}</td>
      <td>{fmtNs(inc.first_seen_ns)}</td>
      <td>
        <code>{inc.environment.slice(0, 8)}…</code>
      </td>
      <td>{inc.resolved_ns ? fmtNs(inc.resolved_ns) : "—"}</td>
      <td>
        <button type="button" className="link" onClick={() => onInspect(inc.id)}>
          Inspect
        </button>
      </td>
    </tr>
  );
}
