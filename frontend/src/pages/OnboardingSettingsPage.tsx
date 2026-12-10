import React, { useEffect, useState } from "react";
import { Button, StatusBadge } from "../components/ui";
import { Health, json, MeInfo, OrgMember, ProjectSettings, Tab } from "../types";

type SettingsView = "connect" | "manage";
type SourceMethod = "instrumented" | "github" | "http";

const SERVICE_NAME_PATTERN = /^[a-zA-Z0-9._-]+$/;

const SOURCE_METHODS: {
  id: SourceMethod;
  title: string;
  summary: string;
  needs: string;
  whereToGet: string;
  whereToEnter: string;
  signals: string;
  command: (serviceName: string) => string;
}[] = [
  {
    id: "instrumented",
    title: "Instrumented application",
    summary: "Send application logs, latency metrics, distributed traces, and deployment markers.",
    needs: "An integration key, your service name, and the local TLS CA certificate (.local/cert.pem) when using HTTPS locally.",
    whereToGet: "Generate an integration key below for this service.",
    whereToEnter: "Pass as Authorization: Bearer <YOUR_INTEGRATION_KEY> to /api/v1/ingest/* endpoints or configure your collector.",
    signals: "Logs, metrics, parent/child traces, and deployment events.",
    command: serviceName =>
      `curl --cacert .local/cert.pem -X POST https://localhost:18443/api/v1/ingest/logs \\\n` +
      `  -H "Authorization: Bearer <YOUR_INTEGRATION_KEY>" \\\n` +
      `  -H "Content-Type: application/json" \\\n` +
      `  -d '{"items":[{"source_event_id":"00000000-0000-4000-8000-000000000001","time_unix_nano":1796920000000000000,"service":"${serviceName}","environment":"prod","severity":"INFO","body":"Hello from ${serviceName}"}]}'`,
  },
  {
    id: "github",
    title: "GitHub Status connector",
    summary: "Poll GitHub Status API v2 for component availability and external incident updates.",
    needs: "An integration key, Python virtualenv (.venv/bin/python), and outbound HTTPS access to www.githubstatus.com.",
    whereToGet: "Generate an integration key below for this service.",
    whereToEnter: "Set GITHUB_INGEST_KEY in your shell environment before running scripts/connectors/github_status.py.",
    signals: "External component health metrics and provider incident logs (unscored by internal ML models).",
    command: serviceName =>
      `GITHUB_INGEST_KEY="<YOUR_INTEGRATION_KEY>" \\\n` +
      `GITHUB_SERVICE_NAME="${serviceName}" \\\n` +
      `SRE_API_BASE="https://localhost:18443" \\\n` +
      `SRE_TLS_CA=".local/cert.pem" \\\n` +
      `.venv/bin/python scripts/connectors/github_status.py --once`,
  },
  {
    id: "http",
    title: "Direct HTTP / custom script",
    summary: "Push structured JSON logs or metric samples directly from cron jobs, CI pipelines, or custom scripts.",
    needs: "An integration key and a UUIDv4 source_event_id per event for idempotent replay.",
    whereToGet: "Generate an integration key below for this service.",
    whereToEnter: "Send in the Authorization: Bearer <YOUR_INTEGRATION_KEY> HTTP header.",
    signals: "Logs (/api/v1/ingest/logs) or metrics (/api/v1/ingest/metrics).",
    command: serviceName =>
      `curl --cacert .local/cert.pem -X POST https://localhost:18443/api/v1/ingest/metrics \\\n` +
      `  -H "Authorization: Bearer <YOUR_INTEGRATION_KEY>" \\\n` +
      `  -H "Content-Type: application/json" \\\n` +
      `  -d '{"items":[{"source_event_id":"00000000-0000-4000-8000-000000000002","time_unix_nano":1796920000000000000,"service":"${serviceName}","environment":"prod","metric_name":"http_server_duration_ms","metric_type":"gauge","value":42.5,"unit":"ms"}]}'`,
  },
];

export function OnboardingSettingsPage({
  view,
  onChangeView,
  token,
  me,
  settingsData,
  members,
  selectedServiceId,
  issuedKey,
  settingsMsg,
  settingsErr,
  onSetIssuedKey,
  onSetMsg,
  onSetErr,
  onSwitchProject,
  onSwitchService,
  onNavigateTab,
  onRefresh,
  onLogout,
  apiMutate,
}: {
  view: SettingsView;
  onChangeView: (v: SettingsView) => void;
  token: string;
  me: MeInfo | null;
  settingsData: ProjectSettings | null;
  members: OrgMember[];
  selectedServiceId: string;
  issuedKey: { integration: string; environment: string; api_key: string } | null;
  settingsMsg: string;
  settingsErr: string;
  onSetIssuedKey: (k: { integration: string; environment: string; api_key: string } | null) => void;
  onSetMsg: (m: string) => void;
  onSetErr: (e: string) => void;
  onSwitchProject: (projectId: string) => void;
  onSwitchService: (serviceId: string) => void;
  onNavigateTab: (t: Tab) => void;
  onRefresh: () => void;
  onLogout: () => void;
  apiMutate: (path: string, method: string, body?: unknown) => Promise<any>;
}) {
  // Connect a source stepper state
  const hasSelectedServiceInProject = Boolean(
    settingsData?.services.some(s => s.service === selectedServiceId)
  );
  const [activeStep, setActiveStep] = useState<1 | 2 | 3 | 4>(() =>
    hasSelectedServiceInProject ? 3 : 2
  );
  const [creatingProject, setCreatingProject] = useState(false);
  const [newProjectName, setNewProjectName] = useState("");
  const [projectFieldErr, setProjectFieldErr] = useState("");
  const [creatingService, setCreatingService] = useState(false);
  const [newServiceName, setNewServiceName] = useState("");
  const [serviceFieldErr, setServiceFieldErr] = useState("");
  const [sourceMethod, setSourceMethod] = useState<SourceMethod>("instrumented");
  const [submitting, setSubmitting] = useState(false);
  const [copiedKey, setCopiedKey] = useState(false);

  // Step 4 verification state
  const [connHealth, setConnHealth] = useState<Health | null>(null);
  const [connLoading, setConnLoading] = useState(false);
  const [connErr, setConnErr] = useState("");

  // Manage settings local state (preserved on failed submission + inline confirmations)
  const [projNameInput, setProjNameInput] = useState(settingsData?.name || "");
  const [maxEventsInput, setMaxEventsInput] = useState(String(settingsData?.max_events_per_minute ?? 6000));
  const [maxQueueInput, setMaxQueueInput] = useState(String(settingsData?.max_queue_depth ?? 10000));
  const [manageServiceInput, setManageServiceInput] = useState("");
  const [manageServiceErr, setManageServiceErr] = useState("");
  const [confirmAction, setConfirmAction] = useState<{
    type: "rotate" | "revoke" | "revoke-sessions";
    id?: string;
    label: string;
  } | null>(null);

  // Sync project details inputs when settingsData switches projects
  useEffect(() => {
    if (!settingsData) return;
    setProjNameInput(settingsData.name);
    setMaxEventsInput(String(settingsData.max_events_per_minute));
    setMaxQueueInput(String(settingsData.max_queue_depth));
  }, [settingsData?.project, settingsData?.name, settingsData?.max_events_per_minute, settingsData?.max_queue_depth]);

  // Clear connection verification state when project or service changes
  useEffect(() => {
    setConnHealth(null);
    setConnErr("");
    setCopiedKey(false);
    setConfirmAction(null);
  }, [settingsData?.project, selectedServiceId]);

  if (!settingsData) return null;

  const canManageServices = settingsData.role === "org_admin" || settingsData.role === "sre_engineer";
  const isAdmin = settingsData.role === "org_admin";

  const activeService: { service: string; name: string } | undefined =
    settingsData.services.find(s => s.service === selectedServiceId) || settingsData.services[0];

  const serviceIntegrations = activeService
    ? settingsData.integrations.filter(ig => ig.service === activeService.service)
    : [];

  async function checkConnection(serviceUuid: string) {
    setConnLoading(true);
    setConnErr("");
    try {
      const h = (await json(`/api/v1/services/${serviceUuid}/health`, {
        headers: { Authorization: "Bearer " + token },
      })) as Health;
      setConnHealth(h);
    } catch (err) {
      setConnHealth(null);
      setConnErr((err as Error).message || "Unable to check connection.");
    } finally {
      setConnLoading(false);
    }
  }

  // Derive connection status for Step 4
  function getConnectionSummary(): {
    label: "Waiting for first event" | "Receiving data" | "Last seen" | "Unable to check";
    badge: "pending" | "healthy" | "ready" | "critical";
    timestamp: string;
    detail: string;
    nextTab: { tab: Tab; label: string } | null;
  } {
    if (connErr) {
      return {
        label: "Unable to check",
        badge: "critical",
        timestamp: "Check failed",
        detail: connErr,
        nextTab: null,
      };
    }
    if (!connHealth) {
      return {
        label: "Waiting for first event",
        badge: "pending",
        timestamp: "Not checked yet",
        detail: "Click Check connection after sending your first event.",
        nextTab: null,
      };
    }
    const latestHb = connHealth.integrations[0];
    const totalSignals =
      connHealth.counts.logs +
      connHealth.counts.metrics +
      connHealth.counts.spans +
      connHealth.counts.deployments;
    const nextTab: { tab: Tab; label: string } | null =
      connHealth.counts.logs > 0
        ? { tab: "logs", label: "View logs" }
        : connHealth.counts.metrics > 0
          ? { tab: "metrics", label: "View metrics" }
          : connHealth.counts.spans > 0
            ? { tab: "traces", label: "View traces" }
            : connHealth.counts.deployments > 0
              ? { tab: "deployments", label: "View deployments" }
              : null;

    if (latestHb?.connected || totalSignals > 0) {
      return {
        label: "Receiving data",
        badge: "healthy",
        timestamp: latestHb?.last_seen_at
          ? new Date(latestHb.last_seen_at).toISOString()
          : "Persisted in last 15m",
        detail: `${connHealth.counts.logs} logs, ${connHealth.counts.metrics} metrics, ${connHealth.counts.spans} traces, ${connHealth.counts.deployments} deployments (15m).`,
        nextTab,
      };
    }
    if (latestHb) {
      return {
        label: "Last seen",
        badge: "ready",
        timestamp: new Date(latestHb.last_seen_at).toISOString(),
        detail: `Last signal: ${latestHb.last_signal_type} (${latestHb.events_accepted} accepted total). No events in the last 120s.`,
        nextTab,
      };
    }
    return {
      label: "Waiting for first event",
      badge: "pending",
      timestamp: "No events recorded yet",
      detail: "Start your connector or post a test event, verify an HTTP 202 response, then check again.",
      nextTab: null,
    };
  }

  const connSummary = getConnectionSummary();
  const activeMethodObj = SOURCE_METHODS.find(m => m.id === sourceMethod) || SOURCE_METHODS[0];

  return (
    <div className="home-stack" aria-label="Onboarding and settings">
      {/* Compact Scope Summary + View Switcher */}
      <section className="panel">
        <div className="onb-header-row">
          <div>
            <p className="muted" style={{ margin: 0, fontSize: "0.85rem" }}>
              Organization: <strong>{settingsData.organization}</strong> · Project:{" "}
              <strong>{settingsData.name}</strong> · Service:{" "}
              <strong>{activeService ? activeService.name : "None selected"}</strong> · Role:{" "}
              <StatusBadge status={settingsData.role} />
            </p>
          </div>
          <div className="onb-view-tabs" role="tablist" aria-label="Workspace sections">
            <button
              type="button"
              role="tab"
              aria-selected={view === "connect"}
              className={`onb-view-tab${view === "connect" ? " is-active" : ""}`}
              onClick={() => onChangeView("connect")}
            >
              Connect a source
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === "manage"}
              className={`onb-view-tab${view === "manage" ? " is-active" : ""}`}
              onClick={() => onChangeView("manage")}
            >
              Manage settings
            </button>
          </div>
        </div>
        {settingsMsg && (
          <p role="status" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
            {settingsMsg}
          </p>
        )}
        {settingsErr && (
          <p role="alert" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
            {settingsErr}
          </p>
        )}
      </section>

      {view === "connect" ? (
        <div className="onb-stepper" data-testid="connect-source-flow">
          {/* STEP 1: CHOOSE A PROJECT */}
          <section className={`panel onb-step${activeStep === 1 ? " is-current" : ""}`} aria-labelledby="step-1-heading">
            <div className="onb-step-head">
              <div>
                <span className="onb-step-num">Step 1</span>
                <h2 id="step-1-heading" style={{ margin: "0.15rem 0 0" }}>
                  Choose a project
                </h2>
              </div>
              {activeStep > 1 && (
                <div className="onb-step-summary">
                  <span className="muted">
                    {settingsData.organization} / <strong>{settingsData.name}</strong>
                  </span>
                  <Button type="button" variant="secondary" onClick={() => setActiveStep(1)}>
                    Edit
                  </Button>
                </div>
              )}
            </div>

            {activeStep === 1 && (
              <div className="onb-step-body">
                <p className="muted">A project groups the services your team monitors.</p>
                <div className="onb-field-grid">
                  <div>
                    <label htmlFor="onb-readonly-org">Organization (read-only)</label>
                    <input id="onb-readonly-org" value={settingsData.organization} disabled readOnly />
                  </div>
                  <div>
                    <label htmlFor="onb-project-select">Project (required)</label>
                    <select
                      id="onb-project-select"
                      value={settingsData.project}
                      onChange={e => {
                        onSetIssuedKey(null);
                        onSwitchProject(e.target.value);
                      }}
                    >
                      {(me?.projects || []).map(p => (
                        <option key={p.project} value={p.project}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {isAdmin && (
                  <div style={{ marginTop: "0.9rem" }}>
                    {!creatingProject ? (
                      <div className="onb-actions-row">
                        <Button type="button" onClick={() => setActiveStep(2)}>
                          Continue to service
                        </Button>
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => {
                            setCreatingProject(true);
                            setProjectFieldErr("");
                          }}
                        >
                          Create project
                        </Button>
                      </div>
                    ) : (
                      <form
                        className="onb-inline-card"
                        onSubmit={async e => {
                          e.preventDefault();
                          const trimmed = newProjectName.trim();
                          if (!trimmed) {
                            setProjectFieldErr("Enter a project name.");
                            return;
                          }
                          setSubmitting(true);
                          setProjectFieldErr("");
                          onSetErr("");
                          try {
                            const created = await apiMutate(`/api/v1/orgs/${settingsData.org}/projects`, "POST", {
                              name: trimmed,
                            });
                            onSetMsg(`Created project ${created.name}`);
                            setNewProjectName("");
                            setCreatingProject(false);
                            onSetIssuedKey(null);
                            onSwitchProject(created.project);
                            onRefresh();
                            setActiveStep(2);
                          } catch (err) {
                            setProjectFieldErr((err as Error).message);
                          } finally {
                            setSubmitting(false);
                          }
                        }}
                      >
                        <label htmlFor="onb-new-project-name">Project name (required)</label>
                        <input
                          id="onb-new-project-name"
                          value={newProjectName}
                          onChange={e => setNewProjectName(e.target.value)}
                          placeholder="Real World Monitoring"
                          aria-invalid={Boolean(projectFieldErr)}
                        />
                        {projectFieldErr && (
                          <p role="alert" className="onb-field-err">
                            {projectFieldErr}
                          </p>
                        )}
                        <div className="onb-actions-row" style={{ marginTop: "0.75rem" }}>
                          <Button type="submit" disabled={submitting}>
                            {submitting ? "Creating…" : "Create project"}
                          </Button>
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={submitting}
                            onClick={() => {
                              setCreatingProject(false);
                              setProjectFieldErr("");
                            }}
                          >
                            Cancel
                          </Button>
                        </div>
                      </form>
                    )}
                  </div>
                )}

                {!isAdmin && (
                  <div className="onb-actions-row" style={{ marginTop: "0.9rem" }}>
                    <Button type="button" onClick={() => setActiveStep(2)}>
                      Continue to service
                    </Button>
                  </div>
                )}
              </div>
            )}
          </section>

          {/* STEP 2: CHOOSE A SERVICE */}
          <section className={`panel onb-step${activeStep === 2 ? " is-current" : ""}`} aria-labelledby="step-2-heading">
            <div className="onb-step-head">
              <div>
                <span className="onb-step-num">Step 2</span>
                <h2 id="step-2-heading" style={{ margin: "0.15rem 0 0" }}>
                  Choose a service
                </h2>
              </div>
              {activeStep > 2 && activeService && (
                <div className="onb-step-summary">
                  <span className="muted">
                    Service: <strong>{activeService.name}</strong>
                  </span>
                  <Button type="button" variant="secondary" onClick={() => setActiveStep(2)}>
                    Edit
                  </Button>
                </div>
              )}
            </div>

            {activeStep === 2 && (
              <div className="onb-step-body">
                <p className="muted">A service is the application or feed whose data you want to see.</p>

                {settingsData.services.length > 0 && !creatingService && (
                  <div className="onb-field-grid">
                    <div>
                      <label htmlFor="onb-existing-service">Existing service (required)</label>
                      <select
                        id="onb-existing-service"
                        value={activeService?.service || ""}
                        onChange={e => {
                          onSetIssuedKey(null);
                          onSwitchService(e.target.value);
                        }}
                      >
                        {settingsData.services.map(s => (
                          <option key={s.service} value={s.service}>
                            {s.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                )}

                {!settingsData.services.length && !creatingService && (
                  <p className="muted">No services are registered in this project yet.</p>
                )}

                {!creatingService ? (
                  <div className="onb-actions-row" style={{ marginTop: "0.9rem" }}>
                    {activeService && (
                      <Button type="button" onClick={() => setActiveStep(3)}>
                        Continue to connection
                      </Button>
                    )}
                    {canManageServices && (
                      <Button
                        type="button"
                        variant={activeService ? "secondary" : "primary"}
                        onClick={() => {
                          setCreatingService(true);
                          setServiceFieldErr("");
                        }}
                      >
                        Register a new service
                      </Button>
                    )}
                  </div>
                ) : (
                  <form
                    className="onb-inline-card"
                    onSubmit={async e => {
                      e.preventDefault();
                      const trimmed = newServiceName.trim();
                      if (!trimmed) {
                        setServiceFieldErr("Enter a service name.");
                        return;
                      }
                      if (!SERVICE_NAME_PATTERN.test(trimmed)) {
                        setServiceFieldErr(
                          "Use only letters, numbers, dots (.), underscores (_), or hyphens (-) with no spaces."
                        );
                        return;
                      }
                      setSubmitting(true);
                      setServiceFieldErr("");
                      onSetErr("");
                      try {
                        const created = await apiMutate(
                          `/api/v1/projects/${settingsData.project}/services`,
                          "POST",
                          { name: trimmed }
                        );
                        onSetMsg(`Registered service ${created.name}`);
                        setNewServiceName("");
                        setCreatingService(false);
                        onSetIssuedKey(null);
                        onSwitchService(created.service);
                        onRefresh();
                        setActiveStep(3);
                      } catch (err) {
                        setServiceFieldErr((err as Error).message);
                      } finally {
                        setSubmitting(false);
                      }
                    }}
                  >
                    <label htmlFor="onb-new-service-name">Service name (required)</label>
                    <input
                      id="onb-new-service-name"
                      value={newServiceName}
                      onChange={e => setNewServiceName(e.target.value)}
                      placeholder="classify-frontend"
                      maxLength={128}
                      aria-invalid={Boolean(serviceFieldErr)}
                    />
                    <p className="muted" style={{ fontSize: "0.82rem", margin: "0.35rem 0 0" }}>
                      Examples: <code>classify-frontend</code>, <code>orders-api</code>, <code>github-status</code>.
                      Allowed: 1–128 characters using letters, numbers, <code>.</code>, <code>_</code>, or{" "}
                      <code>-</code>. Environment scopes are assigned automatically when you generate an integration key.
                    </p>
                    {serviceFieldErr && (
                      <p role="alert" className="onb-field-err">
                        {serviceFieldErr}
                      </p>
                    )}
                    <div className="onb-actions-row" style={{ marginTop: "0.75rem" }}>
                      <Button type="submit" disabled={submitting}>
                        {submitting ? "Registering…" : "Register service"}
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={submitting}
                        onClick={() => {
                          setCreatingService(false);
                          setServiceFieldErr("");
                        }}
                      >
                        Cancel
                      </Button>
                    </div>
                  </form>
                )}
              </div>
            )}
          </section>

          {/* STEP 3: CONNECT THE SOURCE */}
          <section className={`panel onb-step${activeStep === 3 ? " is-current" : ""}`} aria-labelledby="step-3-heading">
            <div className="onb-step-head">
              <div>
                <span className="onb-step-num">Step 3</span>
                <h2 id="step-3-heading" style={{ margin: "0.15rem 0 0" }}>
                  Connect the source
                </h2>
              </div>
              {activeStep > 3 && (
                <div className="onb-step-summary">
                  <span className="muted">
                    Method: <strong>{activeMethodObj.title}</strong>
                  </span>
                  <Button type="button" variant="secondary" onClick={() => setActiveStep(3)}>
                    Edit
                  </Button>
                </div>
              )}
            </div>

            {activeStep === 3 && (
              <div className="onb-step-body">
                {!activeService ? (
                  <p className="muted">Select or register a service in Step 2 first.</p>
                ) : (
                  <>
                    <p className="muted">What are you connecting for <strong>{activeService.name}</strong>?</p>
                    <div className="onb-method-grid" role="radiogroup" aria-label="Connection method">
                      {SOURCE_METHODS.map(m => {
                        const selected = sourceMethod === m.id;
                        return (
                          <button
                            key={m.id}
                            type="button"
                            role="radio"
                            aria-checked={selected}
                            className={`onb-method-card${selected ? " is-selected" : ""}`}
                            onClick={() => setSourceMethod(m.id)}
                          >
                            <strong>{m.title}</strong>
                            <span className="muted">{m.summary}</span>
                          </button>
                        );
                      })}
                    </div>

                    <div className="onb-inline-card" style={{ marginTop: "0.9rem" }}>
                      <dl className="onb-detail-list">
                        <div>
                          <dt>What you need</dt>
                          <dd>{activeMethodObj.needs}</dd>
                        </div>
                        <div>
                          <dt>Where to obtain it</dt>
                          <dd>{activeMethodObj.whereToGet}</dd>
                        </div>
                        <div>
                          <dt>Where to enter it</dt>
                          <dd>{activeMethodObj.whereToEnter}</dd>
                        </div>
                        <div>
                          <dt>Signals produced</dt>
                          <dd>{activeMethodObj.signals}</dd>
                        </div>
                      </dl>

                      <div style={{ marginTop: "0.85rem" }}>
                        {canManageServices ? (
                          <div className="onb-actions-row">
                            <Button
                              type="button"
                              disabled={submitting}
                              onClick={async () => {
                                setSubmitting(true);
                                onSetErr("");
                                try {
                                  const res = await apiMutate(
                                    `/api/v1/services/${activeService.service}/integrations`,
                                    "POST"
                                  );
                                  onSetIssuedKey(res);
                                  setCopiedKey(false);
                                  onSetMsg(`Generated integration key for ${activeService.name}. Status: Waiting for first event.`);
                                  onRefresh();
                                } catch (err) {
                                  onSetErr((err as Error).message);
                                } finally {
                                  setSubmitting(false);
                                }
                              }}
                            >
                              {submitting ? "Generating…" : "Generate integration key"}
                            </Button>
                            <StatusBadge status="pending" label="Waiting for first event" />
                          </div>
                        ) : (
                          <p className="muted" style={{ margin: 0 }}>
                            Read-only: Organization Admin or SRE Engineer role required to generate integration keys.
                          </p>
                        )}
                      </div>

                      {issuedKey && (
                        <div className="onb-key-box" data-testid="issued-key" style={{ marginTop: "0.85rem" }}>
                          <p style={{ margin: "0 0 0.4rem" }}>
                            <strong>Store this key privately</strong> — it is shown once and will not appear again after
                            you refresh or switch projects.
                          </p>
                          <div className="onb-key-row">
                            <code>{issuedKey.api_key}</code>
                            <Button
                              type="button"
                              variant="secondary"
                              onClick={async () => {
                                try {
                                  await navigator.clipboard.writeText(issuedKey.api_key);
                                  setCopiedKey(true);
                                } catch {
                                  setCopiedKey(false);
                                }
                              }}
                            >
                              {copiedKey ? "Copied" : "Copy key"}
                            </Button>
                          </div>
                          {copiedKey && (
                            <p role="status" className="muted" style={{ margin: "0.35rem 0 0", fontSize: "0.82rem" }}>
                              Integration key copied to clipboard.
                            </p>
                          )}
                        </div>
                      )}

                      <div style={{ marginTop: "0.9rem" }}>
                        <p className="muted" style={{ margin: "0 0 0.35rem", fontSize: "0.84rem" }}>
                          Run this command from the repository root (replace <code>&lt;YOUR_INTEGRATION_KEY&gt;</code>):
                        </p>
                        <pre className="onb-code-block">
                          <code>{activeMethodObj.command(activeService.name)}</code>
                        </pre>
                      </div>

                      <div className="onb-actions-row" style={{ marginTop: "0.85rem" }}>
                        <Button
                          type="button"
                          onClick={() => {
                            setActiveStep(4);
                            void checkConnection(activeService.service);
                          }}
                        >
                          Verify connection
                        </Button>
                      </div>
                    </div>
                  </>
                )}
              </div>
            )}
          </section>

          {/* STEP 4: VERIFY THE CONNECTION */}
          <section className={`panel onb-step${activeStep === 4 ? " is-current" : ""}`} aria-labelledby="step-4-heading">
            <div className="onb-step-head">
              <div>
                <span className="onb-step-num">Step 4</span>
                <h2 id="step-4-heading" style={{ margin: "0.15rem 0 0" }}>
                  Verify the connection
                </h2>
              </div>
            </div>

            {activeStep === 4 && (
              <div className="onb-step-body">
                {!activeService ? (
                  <p className="muted">Select a service in Step 2 first.</p>
                ) : (
                  <>
                    <div className="onb-scope-box">
                      <span>
                        Organization: <strong>{settingsData.organization}</strong>
                      </span>
                      <span>
                        Project: <strong>{settingsData.name}</strong>
                      </span>
                      <span>
                        Service: <strong>{activeService.name}</strong>
                      </span>
                      <span>
                        Environment:{" "}
                        <strong>
                          {issuedKey?.environment ||
                            serviceIntegrations[0]?.environment ||
                            "Assigned on key generation"}
                        </strong>
                      </span>
                    </div>

                    <div className="onb-inline-card" style={{ marginTop: "0.85rem" }} data-testid="connection-status-card">
                      <div className="onb-step-head">
                        <div className="onb-actions-row">
                          <StatusBadge status={connSummary.badge} label={connSummary.label} />
                          <span className="muted tabular" style={{ fontSize: "0.86rem" }}>
                            Timestamp: {connSummary.timestamp}
                          </span>
                        </div>
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={connLoading}
                          onClick={() => void checkConnection(activeService.service)}
                        >
                          {connLoading ? "Checking…" : "Check connection"}
                        </Button>
                      </div>

                      <p className="muted" style={{ margin: "0.6rem 0 0" }}>
                        {connSummary.detail}
                      </p>

                      <div className="onb-actions-row" style={{ marginTop: "0.85rem" }}>
                        {connSummary.nextTab ? (
                          <Button type="button" onClick={() => onNavigateTab(connSummary.nextTab!.tab)}>
                            {connSummary.nextTab.label}
                          </Button>
                        ) : (
                          <Button type="button" variant="secondary" onClick={() => setActiveStep(3)}>
                            Back to connection instructions
                          </Button>
                        )}
                      </div>
                    </div>
                  </>
                )}
              </div>
            )}
          </section>
        </div>
      ) : (
        /* MANAGE SETTINGS VIEW */
        <div className="home-stack" data-testid="manage-settings-view">
          {!isAdmin && (
            <p className="muted" role="status">
              Read-only: Organization Admin role required to modify project settings.
            </p>
          )}

          {/* 1. Project details + Advanced quotas (shared form for atomic PUT /settings) */}
          <form
            className="home-stack"
            onSubmit={async e => {
              e.preventDefault();
              setSubmitting(true);
              onSetErr("");
              onSetMsg("");
              try {
                await apiMutate(`/api/v1/projects/${settingsData.project}/settings`, "PUT", {
                  name: projNameInput,
                  max_events_per_minute: Number(maxEventsInput),
                  max_queue_depth: Number(maxQueueInput),
                });
                onSetMsg("Project settings saved.");
                onRefresh();
              } catch (err) {
                onSetErr((err as Error).message);
              } finally {
                setSubmitting(false);
              }
            }}
          >
            <section className="panel" aria-label="Project details">
              <h2 style={{ marginTop: 0 }}>Project details</h2>
              <p className="muted">Rename the active project or review its workspace identifier.</p>
              <div className="filters">
                <label>
                  Project name
                  <input
                    name="name"
                    value={projNameInput}
                    onChange={e => setProjNameInput(e.target.value)}
                    disabled={!isAdmin}
                    required
                  />
                </label>
                {isAdmin && (
                  <Button type="submit" disabled={submitting}>
                    Save settings
                  </Button>
                )}
              </div>
            </section>

            <section className="panel" aria-label="Advanced quotas">
              <h2 style={{ marginTop: 0 }}>Advanced quotas</h2>
              <p className="muted">
                Ingestion limits protect storage and worker throughput. Exceeding events per minute returns HTTP 429;
                reaching max queue depth pauses new ingestion until the worker drains the Redis stream.
              </p>
              <div className="filters">
                <label>
                  Max events / minute (events/min)
                  <input
                    name="max_events_per_minute"
                    type="number"
                    min={1}
                    max={1000000}
                    value={maxEventsInput}
                    onChange={e => setMaxEventsInput(e.target.value)}
                    disabled={!isAdmin}
                    required
                  />
                </label>
                <label>
                  Max queue depth (queued events)
                  <input
                    name="max_queue_depth"
                    type="number"
                    min={10}
                    max={100000}
                    value={maxQueueInput}
                    onChange={e => setMaxQueueInput(e.target.value)}
                    disabled={!isAdmin}
                    required
                  />
                </label>
              </div>
            </section>
          </form>

          {isAdmin && (
            <section className="panel" aria-label="Create project">
              <h2 style={{ marginTop: 0 }}>Create New Project</h2>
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
                    onSetMsg(`Created project ${created.name}`);
                    form.reset();
                    onSetIssuedKey(null);
                    onSwitchProject(created.project);
                    onRefresh();
                  } catch (err) {
                    onSetErr((err as Error).message);
                  }
                }}
              >
                <label>
                  New project name
                  <input name="project_name" placeholder="Real World Monitoring" required />
                </label>
                <Button type="submit">Create project</Button>
              </form>
            </section>
          )}

          {/* 2. Services & integrations */}
          <section className="panel" aria-label="Services and integrations">
            <h2 style={{ marginTop: 0 }}>Services &amp; integrations</h2>
            {canManageServices && (
              <form
                className="filters"
                onSubmit={async e => {
                  e.preventDefault();
                  const trimmed = manageServiceInput.trim();
                  if (!SERVICE_NAME_PATTERN.test(trimmed)) {
                    setManageServiceErr("Use letters, numbers, dots, underscores, or hyphens only.");
                    return;
                  }
                  setManageServiceErr("");
                  try {
                    const s = await apiMutate(`/api/v1/projects/${settingsData.project}/services`, "POST", {
                      name: trimmed,
                    });
                    onSetMsg(`Registered service ${s.name}`);
                    setManageServiceInput("");
                    onRefresh();
                  } catch (err) {
                    onSetErr((err as Error).message);
                  }
                }}
              >
                <label>
                  Register service
                  <input
                    name="service_name"
                    value={manageServiceInput}
                    onChange={e => setManageServiceInput(e.target.value)}
                    placeholder="classify-frontend"
                    required
                  />
                </label>
                <Button type="submit">Add service</Button>
                {manageServiceErr && (
                  <p role="alert" style={{ margin: 0 }}>
                    {manageServiceErr}
                  </p>
                )}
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
                        {canManageServices ? (
                          <button
                            type="button"
                            className="link"
                            onClick={async () => {
                              try {
                                const res = await apiMutate(`/api/v1/services/${s.service}/integrations`, "POST");
                                onSetIssuedKey(res);
                                onSetMsg(`Issued integration key for ${s.name}`);
                                onRefresh();
                              } catch (err) {
                                onSetErr((err as Error).message);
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
              <p className="muted" data-testid="issued-key" style={{ marginTop: "0.75rem" }}>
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
                    {settingsData.integrations.map(ig => {
                      const isConfirmingThis =
                        confirmAction && confirmAction.id === ig.integration;
                      return (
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
                            {canManageServices ? (
                              isConfirmingThis ? (
                                <div className="onb-actions-row">
                                  <span className="muted" style={{ fontSize: "0.82rem" }}>
                                    Confirm {confirmAction.type} for <strong>{ig.service_name}</strong>?
                                  </span>
                                  <Button
                                    type="button"
                                    variant={confirmAction.type === "revoke" ? "danger" : "primary"}
                                    onClick={async () => {
                                      try {
                                        if (confirmAction.type === "rotate") {
                                          const res = await apiMutate(
                                            `/api/v1/integrations/${ig.integration}/rotate`,
                                            "POST"
                                          );
                                          onSetIssuedKey({
                                            integration: res.integration,
                                            environment: ig.environment,
                                            api_key: res.api_key,
                                          });
                                          onSetMsg(`Rotated key for ${ig.service_name}`);
                                        } else {
                                          await apiMutate(
                                            `/api/v1/integrations/${ig.integration}/revoke`,
                                            "POST"
                                          );
                                          onSetMsg(`Revoked keys for ${ig.service_name}`);
                                        }
                                        setConfirmAction(null);
                                        onRefresh();
                                      } catch (err) {
                                        onSetErr((err as Error).message);
                                      }
                                    }}
                                  >
                                    Confirm {confirmAction.type}
                                  </Button>
                                  <Button
                                    type="button"
                                    variant="secondary"
                                    onClick={() => setConfirmAction(null)}
                                  >
                                    Cancel
                                  </Button>
                                </div>
                              ) : (
                                <div className="scope-controls">
                                  <button
                                    type="button"
                                    className="link"
                                    onClick={() =>
                                      setConfirmAction({
                                        type: "rotate",
                                        id: ig.integration,
                                        label: ig.service_name,
                                      })
                                    }
                                  >
                                    Rotate key
                                  </button>
                                  <Button
                                    type="button"
                                    variant="danger"
                                    onClick={() =>
                                      setConfirmAction({
                                        type: "revoke",
                                        id: ig.integration,
                                        label: ig.service_name,
                                      })
                                    }
                                  >
                                    Revoke keys
                                  </Button>
                                </div>
                              )
                            ) : (
                              "Read-only"
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* 3. Members & access */}
          {isAdmin && (
            <section className="panel" aria-label="Members and access">
              <h2 style={{ marginTop: 0 }}>Members &amp; access</h2>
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
                    onSetMsg("Member role saved.");
                    form.reset();
                    onRefresh();
                  } catch (err) {
                    onSetErr((err as Error).message);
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
                      onSetMsg("Service grant added.");
                      onRefresh();
                    } catch (err) {
                      onSetErr((err as Error).message);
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
            </section>
          )}

          {/* Session Security */}
          <section className="panel" aria-label="Session security">
            <h2 style={{ marginTop: 0 }}>Session security</h2>
            <p className="muted">Revoke all active sessions for your account across browsers and tokens.</p>
            {confirmAction?.type === "revoke-sessions" ? (
              <div className="onb-actions-row">
                <span className="muted">
                  Confirm revoking all sessions for <strong>{me?.email || "your account"}</strong>?
                </span>
                <Button
                  type="button"
                  variant="danger"
                  onClick={async () => {
                    try {
                      await apiMutate("/api/v1/auth/sessions/revoke-all", "POST");
                      onLogout();
                    } catch (err) {
                      onSetErr((err as Error).message);
                    }
                  }}
                >
                  Confirm revoke all sessions
                </Button>
                <Button type="button" variant="secondary" onClick={() => setConfirmAction(null)}>
                  Cancel
                </Button>
              </div>
            ) : (
              <Button
                type="button"
                variant="danger"
                onClick={() =>
                  setConfirmAction({
                    type: "revoke-sessions",
                    label: me?.email || "your account",
                  })
                }
              >
                Revoke all sessions
              </Button>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
