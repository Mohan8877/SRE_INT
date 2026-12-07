import React, { FormEvent, useState } from "react";
import { AmbientBackdrop } from "../components/AmbientBackdrop";
import { AppShell, Button, FormField } from "../components/ui";
import { json } from "../types";

export function AuthPages({
  mode,
  resetToken,
  setResetToken,
  notice,
  error,
  setError,
  setNotice,
  onNavigate,
  onSuccess,
}: {
  mode: "login" | "register" | "reset_request" | "reset_confirm";
  resetToken: string;
  setResetToken: (v: string) => void;
  notice: string;
  error: string;
  setError: (v: string) => void;
  setNotice: (v: string) => void;
  onNavigate: (path: "/" | "/login" | "/signup", nextMode?: "login" | "register" | "reset_request" | "reset_confirm") => void;
  onSuccess: (accessToken: string) => void;
}) {
  const [submitting, setSubmitting] = useState(false);
  const [showPw, setShowPw] = useState(false);

  async function handleLogin(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      const s = await json("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(e.currentTarget))),
      });
      onSuccess(s.access_token);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRegister(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      const r = await fetch("/api/v1/auth/register-org", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(e.currentTarget))),
      });
      if (!r.ok) throw new Error(await r.text());
      const s = await r.json();
      onSuccess(s.access_token);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResetRequest(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      const res = await json("/api/v1/auth/password-reset/request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(e.currentTarget))),
      });
      setNotice(res.message);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResetConfirm(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      const r = await fetch("/api/v1/auth/password-reset/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(e.currentTarget))),
      });
      if (!r.ok) throw new Error(await r.text());
      window.history.replaceState(null, "", "/login");
      setResetToken("");
      setNotice("Password updated. Sign in with your new password.");
      onNavigate("/login", "login");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div style={{ position: "relative", minHeight: "100vh", overflowX: "hidden" }}>
      <AmbientBackdrop variant="auth" />
      <div className="page-layer">
        <AppShell
          onLogoClick={() => onNavigate("/")}
      headerRight={
        <>
          <Button type="button" variant="secondary" onClick={() => onNavigate("/")}>
            Overview
          </Button>
          {mode !== "login" && (
            <Button type="button" variant="secondary" onClick={() => onNavigate("/login", "login")}>
              Sign in
            </Button>
          )}
          {mode !== "register" && (
            <Button type="button" onClick={() => onNavigate("/signup", "register")}>
              Create account
            </Button>
          )}
        </>
      }
    >
      <main>
        <div className="auth-grid">
          <aside className="auth-visual" aria-label="Workspace overview">
            <h2>Tenant-isolated observability</h2>
            <p className="muted">
              Sign in to inspect scoped logs, metrics, distributed traces, 2-second GRU latency forecasts, and ranked incident evidence.
            </p>
            <ul className="compact muted">
              <li>Role-based access control across organizations, projects, and services</li>
              <li>Live 90% prediction intervals alongside observed service latency</li>
              <li>Immutable versioned incident reports with JSON export</li>
            </ul>
          </aside>

          <section className="auth-card" aria-label="Authentication">
            {notice && <p role="status">{notice}</p>}

            {mode === "login" && (
              <>
                <h1>Sign in</h1>
                <form onSubmit={handleLogin}>
                  <FormField label="Email">
                    <input name="email" type="email" autoComplete="username" required />
                  </FormField>
                  <label htmlFor="login-password" style={{ marginBottom: "0.45rem" }}>
                    Password
                  </label>
                  <div className="pw-wrap" style={{ marginBottom: "1rem" }}>
                    <input
                      id="login-password"
                      name="password"
                      type={showPw ? "text" : "password"}
                      autoComplete="current-password"
                      required
                    />
                    <Button
                      type="button"
                      variant="secondary"
                      aria-pressed={showPw}
                      aria-label={showPw ? "Hide entry" : "Reveal entry"}
                      onClick={() => setShowPw(v => !v)}
                    >
                      {showPw ? "Hide" : "Show"}
                    </Button>
                  </div>
                  {error && <p role="alert">{error}</p>}
                  <Button type="submit" disabled={submitting}>
                    {submitting ? "Signing in…" : "Sign in"}
                  </Button>
                </form>
                <div className="login-actions">
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => {
                      setError("");
                      onNavigate("/login", "reset_request");
                    }}
                  >
                    Forgot password
                  </Button>
                  <Button
                    type="button"
                    variant="link"
                    onClick={() => {
                      setError("");
                      onNavigate("/signup", "register");
                    }}
                  >
                    Create account
                  </Button>
                </div>
              </>
            )}

            {mode === "register" && (
              <>
                <h1>Create account</h1>
                <p className="muted" style={{ marginTop: 0 }}>
                  Registering creates your organization workspace, default project, and initial admin membership.
                </p>
                <form onSubmit={handleRegister}>
                  <FormField label="Organization name">
                    <input name="organization_name" autoComplete="organization" required />
                  </FormField>
                  <FormField label="Admin email">
                    <input name="email" type="email" autoComplete="username" required />
                  </FormField>
                  <FormField label="Password">
                    <input name="password" type="password" autoComplete="new-password" minLength={6} required />
                  </FormField>
                  {error && <p role="alert">{error}</p>}
                  <Button type="submit" disabled={submitting}>
                    {submitting ? "Creating workspace…" : "Create organization"}
                  </Button>
                </form>
                <div className="login-actions">
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => {
                      setError("");
                      onNavigate("/login", "login");
                    }}
                  >
                    Back to sign in
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => {
                      setError("");
                      onNavigate("/login", "reset_request");
                    }}
                  >
                    Forgot password
                  </Button>
                </div>
              </>
            )}

            {mode === "reset_request" && (
              <>
                <h1>Forgot password</h1>
                <form onSubmit={handleResetRequest}>
                  <FormField label="Account email">
                    <input name="email" type="email" autoComplete="username" required />
                  </FormField>
                  {error && <p role="alert">{error}</p>}
                  <Button type="submit" disabled={submitting}>
                    {submitting ? "Sending…" : "Send reset link"}
                  </Button>
                </form>
                <div className="login-actions">
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => {
                      setError("");
                      onNavigate("/login", "login");
                    }}
                  >
                    Back to sign in
                  </Button>
                  <Button
                    type="button"
                    variant="link"
                    onClick={() => {
                      setError("");
                      onNavigate("/signup", "register");
                    }}
                  >
                    Create account
                  </Button>
                </div>
              </>
            )}

            {mode === "reset_confirm" && (
              <>
                <h1>Reset password</h1>
                <form onSubmit={handleResetConfirm}>
                  <FormField label="Reset token">
                    <input name="token" value={resetToken} onChange={e => setResetToken(e.target.value)} required />
                  </FormField>
                  <FormField label="New password">
                    <input name="new_password" type="password" autoComplete="new-password" minLength={6} required />
                  </FormField>
                  {error && <p role="alert">{error}</p>}
                  <Button type="submit" disabled={submitting}>
                    {submitting ? "Updating…" : "Update password"}
                  </Button>
                </form>
                <div className="login-actions">
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => {
                      setError("");
                      onNavigate("/login", "login");
                    }}
                  >
                    Back to sign in
                  </Button>
                </div>
              </>
            )}
          </section>
        </div>
      </main>
    </AppShell>
      </div>
    </div>
  );
}
