import React, { useEffect, useState } from "react";
import { Button } from "../components/ui";
import { Tab } from "../types";

type Scene = {
  id: string;
  num: string;
  title: string;
  body: string;
  detail: string;
  actionLabel?: string;
  targetTab?: Tab;
  allowedRoles?: string[];
  deniedNote?: string;
  diagram: React.ReactNode;
};

const SCENES: Scene[] = [
  {
    id: "scene-connect",
    num: "01",
    title: "Connect a service",
    body: "An application (orders-api) sends logs, metrics, and traces using a scoped integration key bound to its organization, project, service, and environment.",
    detail:
      "Every event is tagged with tenant scope at ingestion, so teams only ever see telemetry for services they are granted.",
    actionLabel: "Open Onboarding & Settings",
    targetTab: "settings",
    allowedRoles: ["org_admin", "sre_engineer", "developer"],
    deniedNote: "Viewer role has read-only access; an admin or developer issues integration keys.",
    diagram: (
      <svg viewBox="0 0 420 220" className="about-diagram" role="img" aria-label="Scene 1: Connect a service with a scoped integration key">
        <rect x="12" y="28" width="144" height="164" rx="8" fill="#09090D" stroke="#442147" />
        <text x="26" y="54" fill="#C1AFBD" fontSize="11">Application</text>
        <text x="26" y="78" fill="#F2EAF0" fontSize="14" fontWeight="600">orders-api</text>
        <text x="26" y="102" fill="#E8BD90" fontSize="11">Bearer &lt;scoped_key&gt;</text>
        <text x="26" y="132" fill="#C1AFBD" fontSize="10.5">• Logs</text>
        <text x="26" y="150" fill="#C1AFBD" fontSize="10.5">• 2s Metrics</text>
        <text x="26" y="168" fill="#C1AFBD" fontSize="10.5">• Trace spans</text>

        <line x1="162" y1="110" x2="228" y2="110" stroke="#E8BD90" strokeWidth="2.2" />
        <polygon points="228,104 240,110 228,116" fill="#E8BD90" />

        <rect x="246" y="28" width="162" height="164" rx="8" fill="#09090D" stroke="#442147" />
        <text x="260" y="54" fill="#C1AFBD" fontSize="11">Scoped Tenant Boundary</text>
        <text x="260" y="78" fill="#F2EAF0" fontSize="13" fontWeight="600">Org → Project → Service</text>
        <rect x="260" y="96" width="112" height="24" rx="5" fill="#191823" stroke="#73BF69" />
        <text x="272" y="112" fill="#73BF69" fontSize="11">Integration active</text>
        <text x="260" y="144" fill="#C1AFBD" fontSize="10.5">Isolated via RBAC + RLS</text>
        <text x="260" y="164" fill="#C1AFBD" fontSize="10.5">Secrets redacted on ingest</text>
      </svg>
    ),
  },
  {
    id: "scene-request",
    num: "02",
    title: "Follow a request",
    body: "When a checkout request runs, it emits three correlated signals: a log entry, a 2-second latency bucket, and parent/child trace spans.",
    detail:
      "Logs tell you what happened, metrics tell you how big the shift is, and trace spans tell you where the time was spent.",
    actionLabel: "Open Logs",
    targetTab: "logs",
    diagram: (
      <svg viewBox="0 0 420 220" className="about-diagram" role="img" aria-label="Scene 2: Correlated log entry, latency measurement, and parent/child trace spans">
        <rect x="12" y="16" width="396" height="48" rx="6" fill="#09090D" stroke="#442147" />
        <text x="24" y="35" fill="#C1AFBD" fontSize="10">LOG ENTRY (linked by trace_id)</text>
        <text x="24" y="53" fill="#F2EAF0" fontSize="11.5">WARN POST /orders slow · trace_id=54ee8d... · 250.0 ms</text>

        <rect x="12" y="76" width="396" height="54" rx="6" fill="#09090D" stroke="#442147" />
        <text x="24" y="95" fill="#C1AFBD" fontSize="10">2-SECOND METRIC BUCKET</text>
        <text x="24" y="115" fill="#F2A6BC" fontSize="12">mean_latency = 250.0 ms</text>
        <text x="200" y="115" fill="#E8BD90" fontSize="12">forecast = 38.9 ms</text>

        <rect x="12" y="142" width="396" height="64" rx="6" fill="#09090D" stroke="#442147" />
        <text x="24" y="160" fill="#C1AFBD" fontSize="10">TRACE WATERFALL (Illustrative walkthrough)</text>
        <text x="24" y="178" fill="#F2EAF0" fontSize="11">orders-api (parent)</text>
        <rect x="150" y="169" width="210" height="10" rx="3" fill="#F2A6BC" />
        <text x="366" y="178" fill="#F2EAF0" fontSize="10.5">250.0 ms</text>
        <text x="34" y="197" fill="#E8BD90" fontSize="11">↳ checkout (child)</text>
        <rect x="152" y="188" width="206" height="10" rx="3" fill="#A34054" />
        <text x="366" y="197" fill="#F2A6BC" fontSize="10.5">247.9 ms</text>
      </svg>
    ),
  },
  {
    id: "scene-pipeline",
    num: "03",
    title: "See how data arrives",
    body: "Telemetry travels from your application through either the OpenTelemetry Collector or a direct connector into the ingestion API, then through Redis Streams and the worker into PostgreSQL.",
    detail:
      "Both ingestion paths join at the FastAPI ingestion API, where quotas and validation run before asynchronous worker persistence.",
    actionLabel: "Open Health & Backlog",
    targetTab: "health",
    diagram: (
      <svg viewBox="0 0 420 220" className="about-diagram" role="img" aria-label="Scene 3: Ingestion pipeline from application and collector/connector to API, Redis Streams, worker, and PostgreSQL">
        <rect x="12" y="24" width="110" height="44" rx="6" fill="#09090D" stroke="#442147" />
        <text x="22" y="43" fill="#F2EAF0" fontSize="11" fontWeight="600">OTel Collector</text>
        <text x="22" y="58" fill="#C1AFBD" fontSize="9.5">/v1/logs,metrics,traces</text>

        <rect x="12" y="148" width="110" height="44" rx="6" fill="#09090D" stroke="#442147" />
        <text x="22" y="167" fill="#F2EAF0" fontSize="11" fontWeight="600">Direct Connector</text>
        <text x="22" y="182" fill="#C1AFBD" fontSize="9.5">/api/v1/ingest/*</text>

        <path d="M122 46 L160 96" stroke="#F2A6BC" strokeWidth="1.8" fill="none" />
        <path d="M122 170 L160 120" stroke="#E8BD90" strokeWidth="1.8" fill="none" />

        <rect x="160" y="84" width="76" height="48" rx="6" fill="#09090D" stroke="#E8BD90" />
        <text x="172" y="106" fill="#E8BD90" fontSize="11" fontWeight="600">Ingest API</text>
        <text x="172" y="121" fill="#C1AFBD" fontSize="9">Auth + Quota</text>

        <line x1="236" y1="108" x2="256" y2="108" stroke="#F2EAF0" strokeWidth="1.6" />
        <rect x="256" y="84" width="66" height="48" rx="6" fill="#09090D" stroke="#442147" />
        <text x="266" y="106" fill="#F2EAF0" fontSize="10.5" fontWeight="600">Redis</text>
        <text x="266" y="121" fill="#C1AFBD" fontSize="9">Streams</text>

        <line x1="322" y1="108" x2="340" y2="108" stroke="#F2EAF0" strokeWidth="1.6" />
        <rect x="340" y="34" width="68" height="48" rx="6" fill="#09090D" stroke="#442147" />
        <text x="350" y="55" fill="#F2EAF0" fontSize="10.5" fontWeight="600">Worker</text>
        <text x="350" y="70" fill="#C1AFBD" fontSize="9">Shadow ML</text>

        <line x1="374" y1="82" x2="374" y2="132" stroke="#73BF69" strokeWidth="1.6" />
        <rect x="334" y="132" width="74" height="52" rx="6" fill="#09090D" stroke="#73BF69" />
        <text x="342" y="155" fill="#73BF69" fontSize="10.5" fontWeight="600">PostgreSQL</text>
        <text x="342" y="170" fill="#C1AFBD" fontSize="9">RLS Scoped</text>
      </svg>
    ),
  },
  {
    id: "scene-slowdown",
    num: "04",
    title: "Investigate a slowdown",
    body: "As observed latency climbs above the 90% prediction interval, an incident opens. Inspecting the trace shows the downstream checkout child span occupies 247.9 ms of the 250.0 ms request (leaving 2.1 ms self-time).",
    detail:
      "Illustrative walkthrough: that timing imbalance supports a downstream-delay hypothesis, while explicit uncertainties remind you what telemetry is still missing.",
    actionLabel: "Open Live Forecasts",
    targetTab: "forecasts",
    diagram: (
      <svg viewBox="0 0 420 220" className="about-diagram" role="img" aria-label="Scene 4: Rising latency breaches 90% prediction interval and opens incident with downstream checkout delay">
        <rect x="12" y="14" width="396" height="114" rx="6" fill="#09090D" stroke="#442147" />
        <text x="24" y="32" fill="#C1AFBD" fontSize="10">ILLUSTRATIVE WALKTHROUGH · LATENCY SPIKE</text>
        <polygon points="36,74 140,70 240,66 340,62 390,60 390,104 340,106 240,108 140,110 36,112" fill="rgb(102 34 72 / 26%)" />
        <path d="M36,92 L140,89 L240,86 L340,84 L390,82" fill="none" stroke="#E8BD90" strokeWidth="1.8" strokeDasharray="5 3" />
        <path d="M36,96 L140,93 L220,88 L295,48 L390,26" fill="none" stroke="#F2A6BC" strokeWidth="2.3" />
        <circle cx="295" cy="48" r="4.5" fill="#F2495C" />
        <text x="304" y="45" fill="#F2495C" fontSize="10" fontWeight="600">Incident opened</text>

        <rect x="12" y="138" width="396" height="68" rx="6" fill="#09090D" stroke="#E8BD90" />
        <text x="24" y="158" fill="#F2EAF0" fontSize="11.5" fontWeight="600">#1 Downstream delay in checkout (Heuristic score: 0.78)</text>
        <text x="24" y="177" fill="#C1AFBD" fontSize="10.5">Evidence: checkout child 247.9 ms of 250.0 ms orders-api parent</text>
        <text x="24" y="195" fill="#C1AFBD" fontSize="10.5">Uncertainty: downstream pod CPU/DB metrics not attached</text>
      </svg>
    ),
  },
  {
    id: "scene-recovery",
    num: "05",
    title: "Review recovery and share findings",
    body: "After an engineer remediates the downstream bottleneck outside the tool, healthy 2-second intervals return, the incident resolves, and the operator archives an immutable, redacted report (JSON + PDF).",
    detail:
      "Archived versions freeze the exact timeline, hypotheses, and notes at archive time so postmortems stay auditable.",
    actionLabel: "Open Incident Center",
    targetTab: "incidents",
    diagram: (
      <svg viewBox="0 0 420 220" className="about-diagram" role="img" aria-label="Scene 5: Healthy intervals return, incident resolves, and immutable report is archived">
        <rect x="12" y="18" width="396" height="82" rx="6" fill="#09090D" stroke="#442147" />
        <text x="24" y="38" fill="#C1AFBD" fontSize="10">RECOVERY &amp; RESOLUTION</text>
        <path d="M26,78 L110,42 L180,44 L240,80 L390,82" fill="none" stroke="#F2A6BC" strokeWidth="2.2" />
        <rect x="278" y="48" width="114" height="22" rx="4" fill="#191823" stroke="#73BF69" />
        <text x="290" y="63" fill="#73BF69" fontSize="10.5" fontWeight="600">Status: RESOLVED</text>

        <rect x="12" y="114" width="396" height="90" rx="6" fill="#09090D" stroke="#442147" />
        <text x="24" y="136" fill="#F2EAF0" fontSize="12" fontWeight="600">Archived Investigation Report v1 (immutable · redacted)</text>
        <text x="24" y="154" fill="#C1AFBD" fontSize="10.5">Snapshot frozen · secrets stripped · later notes go to v2</text>
        <rect x="24" y="168" width="116" height="26" rx="5" fill="#191823" stroke="#442147" />
        <text x="42" y="185" fill="#F2EAF0" fontSize="10.5">Download JSON</text>
        <rect x="152" y="168" width="116" height="26" rx="5" fill="#E8BD90" />
        <text x="172" y="185" fill="#09090D" fontSize="10.5" fontWeight="600">Download PDF</text>
      </svg>
    ),
  },
];

export function AboutPage({
  role,
  onNavigateTab,
}: {
  role: string;
  onNavigateTab: (t: Tab) => void;
}) {
  const [activeId, setActiveId] = useState<string>(SCENES[0].id);

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const els = Array.from(document.querySelectorAll("[data-scene-id]"));
    const obs = new IntersectionObserver(
      entries => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const id = entry.target.getAttribute("data-scene-id");
            if (id) setActiveId(id);
          }
        }
      },
      { rootMargin: "-25% 0px -45% 0px", threshold: 0.1 }
    );
    els.forEach(el => obs.observe(el));
    return () => obs.disconnect();
  }, []);

  const currentScene = SCENES.find(s => s.id === activeId) || SCENES[0];

  return (
    <div className="about-canvas" data-testid="about-walkthrough">
      <header style={{ display: "grid", gap: "0.6rem", padding: 0, border: 0 }}>
        <div className="hyp-head">
          <span className="badge">Illustrative walkthrough</span>
          <span className="muted" style={{ fontSize: "0.84rem" }}>
            Example scenario: a checkout request becomes slow
          </span>
        </div>
        <h2 style={{ margin: 0, fontSize: "clamp(1.3rem, 2.1vw, 1.75rem)" }}>
          How does an event from my application become something I can investigate?
        </h2>
        <p className="muted" style={{ margin: 0, maxWidth: "54rem" }}>
          Follow one request from initial service onboarding through ingestion, anomaly detection, trace isolation, and report archiving. External feeds (such as GitHub Status or live event streams) demonstrate external monitoring, while the forecasts and incident example below use compatible <code>orders-api</code> telemetry.
        </p>
        <nav className="about-anchors" aria-label="Walkthrough scenes">
          {SCENES.map(s => (
            <a
              key={s.id}
              href={`#${s.id}`}
              onClick={() => setActiveId(s.id)}
              style={{
                color: activeId === s.id ? "var(--accent)" : "var(--info)",
                fontWeight: activeId === s.id ? 600 : 500,
              }}
            >
              {s.num}. {s.title}
            </a>
          ))}
        </nav>
      </header>

      <div className="about-flow-grid">
        <div className="about-spine">
          {SCENES.map(scene => {
            const isActive = scene.id === activeId;
            const permitted = !scene.allowedRoles || scene.allowedRoles.includes(role);
            return (
              <article
                key={scene.id}
                id={scene.id}
                data-scene-id={scene.id}
                className={`about-scene${isActive ? " is-active" : ""}`}
                onFocus={() => setActiveId(scene.id)}
              >
                <span className="about-scene-node" aria-hidden="true" />
                <span className="story-kicker">Scene {scene.num}</span>
                <h2 style={{ margin: "0.25rem 0 0.5rem", fontSize: "1.2rem" }}>{scene.title}</h2>
                <p style={{ margin: "0 0 0.5rem" }}>{scene.body}</p>
                <p className="muted" style={{ margin: "0 0 0.85rem", fontSize: "0.9rem" }}>
                  {scene.detail}
                </p>

                <div className="about-mobile-diagram">{scene.diagram}</div>

                {scene.targetTab && scene.actionLabel && (
                  permitted ? (
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => onNavigateTab(scene.targetTab!)}
                    >
                      {scene.actionLabel}
                    </Button>
                  ) : (
                    <p className="muted" style={{ margin: 0, fontSize: "0.85rem" }}>
                      {scene.deniedNote}
                    </p>
                  )
                )}
              </article>
            );
          })}
        </div>

        <aside className="about-sticky-stage" aria-label="Active scene illustration">
          <div className="hyp-head" style={{ marginBottom: "0.75rem" }}>
            <strong>
              {currentScene.num} · {currentScene.title}
            </strong>
            <span className="badge">Illustrative walkthrough</span>
          </div>
          {currentScene.diagram}
          <p className="muted" style={{ margin: "0.85rem 0 0", fontSize: "0.86rem" }}>
            {currentScene.detail}
          </p>
        </aside>
      </div>

      <footer className="panel" aria-label="Photography credits" style={{ fontSize: "0.84rem" }}>
        <strong style={{ display: "block", marginBottom: "0.35rem" }}>Photography Sources &amp; Licenses</strong>
        <p className="muted" style={{ margin: 0 }}>
          Landing cold aisle by ItsNyoty (Wikimedia Commons, CC BY-SA 4.0) · Home server aisle by BalticServers.com (Wikimedia Commons, CC BY-SA 3.0) · Sign-in operations center by Alan Levine (Wikimedia Commons, CC BY 2.0) · Create-account server rack by Abigor (Wikimedia Commons, CC BY-SA 3.0).
        </p>
      </footer>
    </div>
  );
}
