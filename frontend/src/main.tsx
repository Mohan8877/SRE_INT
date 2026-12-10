import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";
import "./console-theme.css";
import { PageTransition } from "./components/PageTransition";
import { AuthPages } from "./pages/AuthPages";
import { Dashboard } from "./pages/Dashboard";
import { LandingPage } from "./pages/LandingPage";
import { json, Route } from "./types";

function normalizeRoute(pathname: string): Route {
  if (pathname === "/login") return "/login";
  if (pathname === "/signup") return "/signup";
  if (pathname === "/home") return "/home";
  return "/";
}

function TitleReveal({ onDone }: { onDone: () => void }) {
  useEffect(() => {
    const id = window.setTimeout(onDone, 1380);
    return () => window.clearTimeout(id);
  }, [onDone]);

  return (
    <div
      className="title-reveal-overlay"
      data-testid="login-title-reveal"
      role="status"
      aria-label="Opening SRE Intelligence workspace"
    >
      <div className="title-reveal-wordmark">SRE Intelligence</div>
    </div>
  );
}

function App() {
  const params = new URLSearchParams(window.location.search);
  const initialResetToken = params.get("reset_token") || "";
  const hasDeepLink = Boolean(params.get("incident") || params.get("report"));
  const initialPath = normalizeRoute(window.location.pathname);

  const [route, setRoute] = useState<Route>(
    initialResetToken || hasDeepLink ? "/login" : initialPath
  );
  const [authMode, setAuthMode] = useState<"login" | "register" | "reset_request" | "reset_confirm">(
    initialResetToken ? "reset_confirm" : initialPath === "/signup" ? "register" : "login"
  );
  const [token, setToken] = useState("");
  const [ready, setReady] = useState(false);
  const [resetToken, setResetToken] = useState(initialResetToken);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [showLoginReveal, setShowLoginReveal] = useState(false);

  useEffect(() => {
    const onPop = () => {
      const next = normalizeRoute(window.location.pathname);
      setRoute(next);
      if (next === "/signup") setAuthMode("register");
      else if (next === "/login") setAuthMode("login");
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    json("/api/v1/auth/refresh", { method: "POST" })
      .then(s => {
        setToken(s.access_token);
        if (window.location.pathname !== "/home") {
          window.history.replaceState(null, "", `/home${window.location.search}`);
        }
        setRoute("/home");
      })
      .catch(() => {})
      .finally(() => setReady(true));
  }, []);

  function navigate(
    path: Route,
    nextMode?: "login" | "register" | "reset_request" | "reset_confirm"
  ) {
    setError("");
    const search = path === "/home" || path === "/login" ? window.location.search : "";
    if (window.location.pathname !== path) {
      window.history.pushState(null, "", `${path}${search}`);
    }
    setRoute(path);
    if (nextMode) {
      setAuthMode(nextMode);
    } else if (path === "/signup") {
      setAuthMode("register");
    } else if (path === "/login") {
      setAuthMode("login");
    }
  }

  function handleAuthSuccess(accessToken: string) {
    const reduced =
      typeof window !== "undefined" &&
      Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
    setShowLoginReveal(!reduced);
    setToken(accessToken);
    setRoute("/home");
    window.history.replaceState(null, "", `/home${window.location.search}`);
  }

  async function logout() {
    setShowLoginReveal(false);
    try {
      await json("/api/v1/auth/logout", { method: "POST" });
    } catch {
      setError("Sign-out could not be confirmed. Try again.");
    }
    window.history.replaceState(null, "", "/login");
    setAuthMode("login");
    setRoute("/login");
    setToken("");
  }

  if (!ready) {
    return (
      <main>
        <p role="status">Loading session…</p>
      </main>
    );
  }

  if (token) {
    return (
      <>
        <div style={showLoginReveal ? { visibility: "hidden" } : undefined}>
          <Dashboard key={token} token={token} logout={logout} />
        </div>
        {showLoginReveal && <TitleReveal onDone={() => setShowLoginReveal(false)} />}
      </>
    );
  }

  if (route === "/" && !resetToken && !hasDeepLink) {
    return (
      <PageTransition routeKey="/">
        <LandingPage onNavigate={path => navigate(path)} />
      </PageTransition>
    );
  }

  return (
    <PageTransition routeKey={`${route}:${authMode}`}>
      <AuthPages
        mode={authMode}
        resetToken={resetToken}
        setResetToken={setResetToken}
        notice={notice}
        error={error}
        setError={setError}
        setNotice={setNotice}
        onNavigate={navigate}
        onSuccess={handleAuthSuccess}
      />
    </PageTransition>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
