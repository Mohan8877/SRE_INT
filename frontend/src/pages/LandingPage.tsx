import React, { useEffect, useState } from "react";
import switchesPatchUrl from "../assets/real-switches-patch.webp";
import serversRackUrl from "../assets/real-servers-rack.webp";
import technicianNerscUrl from "../assets/real-technician-nersc.webp";
import { Button } from "../components/ui";

export function LandingPage({
  onNavigate,
}: {
  onNavigate: (path: "/login" | "/signup") => void;
}) {
  const [selectedSpan, setSelectedSpan] = useState<"request" | "downstream">("downstream");
  const [visibleSections, setVisibleSections] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") {
      setVisibleSections({ observe: true, trace: true, investigate: true });
      return;
    }
    const els = Array.from(document.querySelectorAll("[data-reveal]"));
    const obs = new IntersectionObserver(
      entries => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const key = entry.target.getAttribute("data-reveal");
            if (key) {
              setVisibleSections(prev => (prev[key] ? prev : { ...prev, [key]: true }));
            }
          }
        }
      },
      { threshold: 0.12 }
    );
    els.forEach(el => obs.observe(el));
    return () => obs.disconnect();
  }, []);

  return (
    <div style={{ position: "relative", minHeight: "100vh", overflowX: "hidden" }}>
      <section className="hero-viewport" aria-label="SRE Intelligence">
        <div className="hero-split">
          <div className="hero-content">
            <h1 className="hero-wordmark" tabIndex={-1}>
              <span className="hero-sre">SRE</span>{" "}
              <span className="hero-intel">Intelligence</span>
            </h1>
            <p className="hero-tagline">Super Intelligence for Site Reliability</p>
            <p className="hero-subline">
              Follow live logs, spot unusual latency, and investigate incidents with traces.
            </p>
            <div className="hero-actions">
              <Button type="button" onClick={() => onNavigate("/signup")}>
                Create account
              </Button>
              <Button type="button" variant="secondary" onClick={() => onNavigate("/login")}>
                Sign in
              </Button>
            </div>
            <a href="#observe" className="hero-explore">
              Explore the platform
            </a>
          </div>

          <div className="hero-robot-stage">
            <div className="hero-robot-plum-glow" aria-hidden="true" />
            <div className="hero-robot-base-highlight" aria-hidden="true" />
            <img
              src="/images/sre-robot.png"
              alt="SRE Intelligence robot holding a live latency waveform display"
              className="hero-robot-img"
            />
          </div>
        </div>
      </section>

      <main className="story-main">
        <section
          id="observe"
          data-reveal="observe"
          className={`story-section${visibleSections.observe ? " is-visible" : ""}`}
          aria-label="Observe"
        >
          <span className="story-kicker">01 · Observe</span>
          <h2>Spot latency shifts before requests pile up</h2>
          <div className="story-grid">
            <div>
              <img src={switchesPatchUrl} alt="19-inch rackmount Ethernet switches and patch panels" className="infra-strip" />
              <p className="muted">
                Compare live 2-second observed latency against the GRU forecast and its 90% prediction interval on the same time axis, so a developer can tell immediately when actual latency breaks above expected bounds.
              </p>
              <p className="muted" style={{ fontSize: "0.86rem" }}>
                Public example · isolated from tenant telemetry.
              </p>
            </div>
            <div className="chart-wrap">
              <div className="chart-legend">
                <span>
                  <span className="chart-dot" style={{ background: "var(--observed)" }} />
                  Observed (ms, solid)
                </span>
                <span>
                  <span className="chart-dot" style={{ background: "var(--forecast)" }} />
                  Forecast (ms, dashed)
                </span>
                <span>
                  <span
                    className="chart-dot"
                    style={{ background: "var(--forecast-band)", border: "1px solid var(--forecast)" }}
                  />
                  90% PI
                </span>
              </div>
              <svg className="chart" viewBox="0 0 420 150" role="img" aria-label="Example latency forecast chart">
                <line x1="36" y1="20" x2="405" y2="20" stroke="var(--border)" strokeWidth="1" />
                <line x1="36" y1="75" x2="405" y2="75" stroke="var(--border)" strokeWidth="1" />
                <line x1="36" y1="125" x2="405" y2="125" stroke="var(--border)" strokeWidth="1" />
                <text x="30" y="24" textAnchor="end" fill="var(--text-muted)" fontSize="10">100 ms</text>
                <text x="30" y="79" textAnchor="end" fill="var(--text-muted)" fontSize="10">50 ms</text>
                <text x="30" y="129" textAnchor="end" fill="var(--text-muted)" fontSize="10">0 ms</text>
                <polygon
                  points="50,62 140,56 230,54 320,48 395,44 395,98 320,100 230,104 140,106 50,108"
                  fill="var(--forecast-band)"
                />
                <path
                  className="chart-series-forecast"
                  d="M50,86 L140,82 L230,78 L320,74 L395,70"
                  fill="none"
                  stroke="var(--forecast)"
                  strokeWidth="2"
                  strokeDasharray="6 4"
                />
                <path
                  className="chart-series-observed"
                  d="M50,92 L140,88 L230,84 L320,52 L395,30"
                  fill="none"
                  stroke="var(--observed)"
                  strokeWidth="2.25"
                />
              </svg>
            </div>
          </div>
        </section>

        <section
          id="trace"
          data-reveal="trace"
          className={`story-section${visibleSections.trace ? " is-visible" : ""}`}
          aria-label="Trace"
        >
          <span className="story-kicker">02 · Trace</span>
          <h2>Separate handler self-time from downstream calls</h2>
          <div className="story-grid">
            <div className="panel">
              <div className="hyp-head" style={{ marginBottom: "0.75rem" }}>
                <strong>Example request waterfall</strong>
                <span className="badge">Example</span>
              </div>
              <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.9rem", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="seg-btn"
                  aria-pressed={selectedSpan === "request"}
                  onClick={() => setSelectedSpan("request")}
                >
                  Request
                </button>
                <button
                  type="button"
                  className="seg-btn"
                  aria-pressed={selectedSpan === "downstream"}
                  onClick={() => setSelectedSpan("downstream")}
                >
                  Downstream call
                </button>
              </div>
              <div className="trace-bar-row">
                <div className="trace-bar-meta">
                  <span style={{ color: selectedSpan === "request" ? "var(--aurora)" : "var(--text)" }}>
                    <strong>orders-api</strong> (parent)
                  </span>
                  <span className="tabular">250.0 ms</span>
                </div>
                <div className="trace-bar-track">
                  <div
                    className={`trace-bar-fill${visibleSections.trace ? " waterfall-draw" : ""}`}
                    style={{ width: "100%", background: "var(--aurora)", opacity: selectedSpan === "request" ? 1 : 0.5 }}
                  />
                </div>
              </div>
              <div className="trace-bar-row" style={{ paddingLeft: "1.2rem" }}>
                <div className="trace-bar-meta">
                  <span style={{ color: selectedSpan === "downstream" ? "var(--critical-text)" : "var(--text)" }}>
                    <strong>↳ checkout</strong> (child)
                  </span>
                  <span className="tabular">247.9 ms</span>
                </div>
                <div className="trace-bar-track">
                  <div
                    className={`trace-bar-fill${visibleSections.trace ? " waterfall-draw" : ""}`}
                    style={{ width: "99.2%", background: "var(--crimson)", opacity: selectedSpan === "downstream" ? 1 : 0.5 }}
                  />
                </div>
              </div>
            </div>

            <div className="panel" aria-live="polite" data-testid="example-explanation">
              <img src={serversRackUrl} alt="Rack-mounted servers and network cabling" className="infra-strip" />
              {selectedSpan === "downstream" ? (
                <>
                  <h3 style={{ marginTop: 0 }}>Downstream call: checkout</h3>
                  <p style={{ marginBottom: "0.45rem" }}>
                    <strong>Checkout occupied 247.9 ms of the 250.0 ms request.</strong>
                  </p>
                  <p className="muted" style={{ margin: 0 }}>
                    With 2.1 ms of parent self-time in orders-api, the latency points directly to the downstream checkout call.
                  </p>
                </>
              ) : (
                <>
                  <h3 style={{ marginTop: 0 }}>Request: orders-api</h3>
                  <p style={{ marginBottom: "0.45rem" }}>
                    <strong>orders-api completed in 250.0 ms total (2.1 ms self-time).</strong>
                  </p>
                  <p className="muted" style={{ margin: 0 }}>
                    Aligned parent and child spans show immediately how much of the request was spent waiting downstream.
                  </p>
                </>
              )}
            </div>
          </div>
        </section>

        <section
          id="investigate"
          data-reveal="investigate"
          className={`story-section${visibleSections.investigate ? " is-visible" : ""}`}
          aria-label="Investigate"
        >
          <span className="story-kicker">03 · Investigate</span>
          <h2>Move from a slow span to ranked evidence and an archived report</h2>
          <div className="story-grid">
            <div className="panel">
              <div className="hyp-head">
                <strong>#1 Downstream delay in checkout</strong>
                <span className="badge">Heuristic ranking score: 0.78</span>
              </div>
              <ul className="compact muted" style={{ marginTop: "0.65rem" }}>
                <li>Linked trace span: <code>checkout</code> (247.9 ms of 250.0 ms parent)</li>
                <li>Metric trigger: Isolation Forest score <code>0.7420</code> (&gt; <code>0.7051</code>)</li>
                <li>Archived report: immutable snapshot <code>v1</code> with JSON download</li>
              </ul>
            </div>
            <div>
              <img src={technicianNerscUrl} alt="Technician with laptop inspecting a server rack" className="infra-strip" />
              <p className="muted">
                Operators inspect ranked hypotheses alongside uncertainties, record structured assessments, and archive reproducible investigation reports scoped by organization and service grants.
              </p>
              <div className="hero-actions" style={{ marginTop: "1rem" }}>
                <Button type="button" onClick={() => onNavigate("/signup")}>
                  Create workspace
                </Button>
                <a href="/login" onClick={e => { e.preventDefault(); onNavigate("/login"); }}>
                  Sign in
                </a>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
