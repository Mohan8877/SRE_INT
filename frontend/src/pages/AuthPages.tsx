import React, { FormEvent, useState } from "react";
import nocOpsUrl from "../assets/real-noc-ops.webp";
import serversRackUrl from "../assets/real-servers-rack.webp";
import { Button, FormField } from "../components/ui";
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

  const authPhotoUrl = mode === "register" ? serversRackUrl : nocOpsUrl;
  const authPhotoAlt =
    mode === "register"
      ? "Rack-mounted servers and network cabling"
      : "Network operations center monitoring desks";

  return (
    <main className="auth-viewport" style={{ maxWidth: "none", margin: 0 }}>
      <div className="auth-split">
        <aside className="auth-photo-pane" aria-label="Workspace overview">
          <img
            src={authPhotoUrl}
            alt={authPhotoAlt}
            className="auth-photo-img"
          />
          <div className="auth-photo-scrim" aria-hidden="true" />
          <div className="auth-photo-crimson" aria-hidden="true" />
          <div className="auth-photo-content">
            <a
              href="/"
              className="auth-back-link"
              onClick={e => {
                e.preventDefault();
                onNavigate("/");
              }}
            >
              ← Back to SRE Intelligence
            </a>
            <h2 className="auth-wordmark">SRE Intelligence</h2>
            <p className="muted" style={{ marginBottom: 0 }}>
              Live 2-second latency forecasts, distributed trace waterfalls, and immutable incident reports.
            </p>
          </div>
        </aside>

        <section className="auth-form-pane" aria-label="Authentication">
          <div className="auth-card auth-form-enter">
          {notice && <p role="status">{notice}</p>}

          {mode === "login" && (
            <>
              <h1 tabIndex={-1}>Sign in</h1>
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
                  Create workspace
                </Button>
              </div>
            </>
          )}

          {mode === "register" && (
            <>
              <h1 tabIndex={-1}>Create workspace</h1>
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
              <h1 tabIndex={-1}>Forgot password</h1>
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
                  Create workspace
                </Button>
              </div>
            </>
          )}

          {mode === "reset_confirm" && (
            <>
              <h1 tabIndex={-1}>Reset password</h1>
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
          </div>
        </section>
      </div>
    </main>
  );
}
