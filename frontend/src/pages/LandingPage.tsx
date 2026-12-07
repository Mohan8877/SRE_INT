import React, { useState } from "react";
import { AmbientBackdrop } from "../components/AmbientBackdrop";
import { AppShell, Button } from "../components/ui";

export function LandingPage({
  onNavigate,
}: {
  onNavigate: (path: "/login" | "/signup") => void;
}) {
  const [selectedSpan, setSelectedSpan] = useState<"request" | "downstream">("downstream");

  return (
    <div style={{ position: "relative", minHeight: "100vh", overflowX: "hidden" }}>
      <AmbientBackdrop variant="hero" />
      <div className="page-layer">
        <AppShell
          headerRight={
            <>
              <a href="#product">Product</a>
              <a href="#example-investigation">Example investigation</a>
              <Button type="button" variant="secondary" onClick={() => onNavigate("/login")}>
                Sign in
              </Button>
              <Button type="button" onClick={() => onNavigate("/signup")}>
                Create workspace
              </Button>
            </>
          }
        >
          <main>
            <section className="landing-hero" aria-label="Introduction">
              <div>
                <h1>See where the slowdown starts.</h1>
                <p className="muted" style={{ fontSize: "1.08rem", maxWidth: "38rem" }}>
                  SRE Intelligence connects live telemetry, latency forecasts, and incident evidence so your team can trace a slowdown to its source.
                </p>
                <div className="landing-actions">
                  <Button type="button" onClick={() => onNavigate("/signup")}>
                    Create workspace
                  </Button>
                  <Button type="button" variant="secondary" onClick={() => onNavigate("/login")}>
                    Sign in
                  </Button>
                  <a href="#example-investigation" style={{ marginLeft: "0.35rem", fontSize: "0.92rem" }}>
                    Explore the example
                  </a>
                </div>
              </div>

              <aside className="trace-sample-card" aria-label="Example trace">
                <div className="hyp-head">
                  <strong>Example trace</strong>
                  <span className="badge">Sample · separate from tenant data</span>
                </div>
                <p className="muted" style={{ fontSize: "0.86rem", margin: "0.4rem 0 0.85rem" }}>
                  Aligned on a 250.0 ms request timeline
                </p>
                <div className="trace-bar-row">
                  <div className="trace-bar-meta">
                    <span>
                      <strong>orders-api</strong> <span className="muted">(parent)</span>
                    </span>
                    <span className="tabular">250.0 ms</span>
                  </div>
                  <div
                    className="trace-bar-track"
                    role="img"
                    aria-label="orders-api parent request lasting 250.0 milliseconds"
                  >
                    <div className="trace-bar-fill" style={{ width: "100%", background: "var(--aurora)" }} />
                  </div>
                </div>
                <div className="trace-bar-row" style={{ paddingLeft: "1.1rem" }}>
                  <div className="trace-bar-meta">
                    <span>
                      <strong>↳ checkout</strong> <span className="muted">(child)</span>
                    </span>
                    <span className="tabular" style={{ color: "var(--critical-text)" }}>
                      247.9 ms
                    </span>
                  </div>
                  <div
                    className="trace-bar-track"
                    role="img"
                    aria-label="checkout child span lasting 247.9 milliseconds"
                  >
                    <div className="trace-bar-fill" style={{ width: "99.2%", background: "var(--crimson)" }} />
                  </div>
                </div>
              </aside>
            </section>

            <section id="example-investigation" className="landing-section" aria-label="Example investigation">
              <h2>Interactive investigation</h2>
              <p className="muted" style={{ maxWidth: "44rem" }}>
                Select a span in this illustrative trace to see how self-time and downstream attribution are separated.
              </p>
              <div className="landing-actions" style={{ marginTop: "0.85rem", marginBottom: "1rem" }}>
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

              <div className="home-split">
                <div className="trace-sample-card">
                  <div className="trace-bar-row" style={{ marginTop: 0 }}>
                    <div className="trace-bar-meta">
                      <span style={{ color: selectedSpan === "request" ? "var(--aurora)" : "var(--text)" }}>
                        <strong>orders-api</strong> · POST /orders
                      </span>
                      <span className="tabular">250.0 ms</span>
                    </div>
                    <div className="trace-bar-track">
                      <div
                        className="trace-bar-fill"
                        style={{
                          width: "100%",
                          background: "var(--aurora)",
                          opacity: selectedSpan === "request" ? 1 : 0.45,
                        }}
                      />
                    </div>
                  </div>
                  <div className="trace-bar-row" style={{ paddingLeft: "1.25rem" }}>
                    <div className="trace-bar-meta">
                      <span style={{ color: selectedSpan === "downstream" ? "var(--critical-text)" : "var(--text)" }}>
                        <strong>↳ checkout</strong> · CLIENT call
                      </span>
                      <span className="tabular">247.9 ms</span>
                    </div>
                    <div className="trace-bar-track">
                      <div
                        className="trace-bar-fill"
                        style={{
                          width: "99.2%",
                          background: "var(--crimson)",
                          opacity: selectedSpan === "downstream" ? 1 : 0.45,
                        }}
                      />
                    </div>
                  </div>
                </div>

                <div className="panel" aria-live="polite" data-testid="example-explanation">
                  {selectedSpan === "downstream" ? (
                    <>
                      <h3 style={{ marginTop: 0 }}>Downstream call: checkout</h3>
                      <p style={{ marginBottom: "0.5rem" }}>
                        <strong>Checkout occupied 247.9 ms of the 250.0 ms request.</strong>
                      </p>
                      <p className="muted" style={{ margin: 0 }}>
                        With only 2.1 ms of parent self-time in orders-api, the latency spike points to the downstream checkout dependency rather than internal handler processing.
                      </p>
                    </>
                  ) : (
                    <>
                      <h3 style={{ marginTop: 0 }}>Request: orders-api</h3>
                      <p style={{ marginBottom: "0.5rem" }}>
                        <strong>orders-api handled the request in 250.0 ms total, with 2.1 ms self-time.</strong>
                      </p>
                      <p className="muted" style={{ margin: 0 }}>
                        Inspecting the parent span alongside its child shows that nearly all wall-clock duration was spent waiting on downstream I/O.
                      </p>
                    </>
                  )}
                </div>
              </div>
            </section>

            <section id="product" className="landing-section">
              <h2>Product walkthrough</h2>
              <div className="feature-grid">
                <div className="card">
                  <div className="hyp-head">
                    <h3 style={{ margin: 0 }}>Observe</h3>
                    <span className="badge">Example</span>
                  </div>
                  <p className="muted" style={{ marginTop: "0.6rem" }}>
                    Inspect scoped logs, metrics, and spans together so engineers can verify what each service actually emitted.
                  </p>
                  <div className="tooltip-box" style={{ fontSize: "0.8rem" }}>
                    <span><code>INFO</code> payment went through · <code>trace=f97727e8ecaa</code></span>
                  </div>
                </div>

                <div className="card">
                  <div className="hyp-head">
                    <h3 style={{ margin: 0 }}>Forecast</h3>
                    <span className="badge">Example</span>
                  </div>
                  <p className="muted" style={{ marginTop: "0.6rem" }}>
                    Compare predicted latency and its 90% interval against live observations as each 2-second bucket arrives.
                  </p>
                  <div className="tooltip-box" style={{ fontSize: "0.8rem" }}>
                    <span>Forecast: <strong style={{ color: "var(--forecast)" }}>38.9 ms</strong> · Observed: <strong style={{ color: "var(--aurora)" }}>17.7 ms</strong></span>
                  </div>
                </div>

                <div className="card">
                  <div className="hyp-head">
                    <h3 style={{ margin: 0 }}>Investigate</h3>
                    <span className="badge">Example</span>
                  </div>
                  <p className="muted" style={{ marginTop: "0.6rem" }}>
                    Review ranked heuristic hypotheses linked directly to the metric trigger, trace spans, and recovery intervals.
                  </p>
                  <div className="tooltip-box" style={{ fontSize: "0.8rem" }}>
                    <span>#1 Downstream delay · Score: <strong>0.78</strong> · Trace linked</span>
                  </div>
                </div>
              </div>
            </section>

            <section className="landing-section" aria-label="Team workflow">
              <h2>Team workflow</h2>
              <div className="editorial-steps">
                <div className="editorial-step">
                  <span className="muted tabular" style={{ fontWeight: 600 }}>01 · Developer</span>
                  <div>
                    <h3 style={{ marginTop: 0 }}>Follow a trace</h3>
                    <p className="muted" style={{ margin: 0 }}>
                      Developers with service grants drill from an anomalous interval straight into parent and child spans to separate handler self-time from downstream calls.
                    </p>
                  </div>
                </div>
                <div className="editorial-step">
                  <span className="muted tabular" style={{ fontWeight: 600 }}>02 · Operator</span>
                  <div>
                    <h3 style={{ marginTop: 0 }}>Review an incident</h3>
                    <p className="muted" style={{ margin: 0 }}>
                      SRE operators inspect the triggering anomaly score, nearby deployments, and recovery evidence, then record structured assessments on the incident timeline.
                    </p>
                  </div>
                </div>
                <div className="editorial-step" style={{ borderBottom: 0 }}>
                  <span className="muted tabular" style={{ fontWeight: 600 }}>03 · Team</span>
                  <div>
                    <h3 style={{ marginTop: 0 }}>Archive the investigation</h3>
                    <p className="muted" style={{ margin: 0 }}>
                      Teams freeze immutable, versioned incident reports capturing evidence IDs, hypotheses, and notes, with permission-checked JSON exports.
                    </p>
                  </div>
                </div>
              </div>
            </section>

            <section className="landing-section" aria-label="Get started">
              <h2>Create your workspace</h2>
              <p className="muted" style={{ maxWidth: "36rem" }}>
                Provision an isolated organization, issue an integration key, and start streaming OTLP telemetry in minutes.
              </p>
              <div className="landing-actions">
                <Button type="button" onClick={() => onNavigate("/signup")}>
                  Create workspace
                </Button>
                <a href="/login" onClick={e => { e.preventDefault(); onNavigate("/login"); }}>
                  Sign in to an existing workspace
                </a>
              </div>
            </section>
          </main>
        </AppShell>
      </div>
    </div>
  );
}
