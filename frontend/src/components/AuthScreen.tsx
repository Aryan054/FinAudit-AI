import { useEffect, useState } from "react";
import { Lock, UserPlus } from "lucide-react";
import { api } from "../api/client";
import type { AuthUser } from "../types";
import { LoginPage } from "./LoginPage";
import { RegisterPage } from "./RegisterPage";

type AuthMode = "login" | "register";

function modeFromPath(): AuthMode | null {
  const path = window.location.pathname.toLowerCase();
  if (path === "/register") return "register";
  if (path === "/login") return "login";
  return null;
}

export function AuthScreen({ onAuthenticated }: { onAuthenticated: (user: AuthUser) => void }) {
  const [mode, setMode] = useState<AuthMode>(() => modeFromPath() || "login");

  const navigateMode = (nextMode: AuthMode) => {
    setMode(nextMode);
    const targetPath = nextMode === "register" ? "/register" : "/login";
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
  };

  useEffect(() => {
    const explicit = modeFromPath();
    if (explicit) {
      setMode(explicit);
    } else {
      api
        .authStatus()
        .then((res) => {
          const initialMode: AuthMode = res.registered ? "login" : "register";
          setMode(initialMode);
          window.history.replaceState(null, "", initialMode === "register" ? "/register" : "/login");
        })
        .catch(() => {});
    }

    const onPopState = () => {
      const m = modeFromPath();
      if (m) setMode(m);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "grid",
        placeItems: "center",
        padding: 24,
        background:
          "radial-gradient(circle at top right, rgba(99,102,241,0.18), transparent 45%), radial-gradient(circle at bottom left, rgba(34,211,238,0.10), transparent 45%), var(--bg-primary)",
      }}
    >
      <div className="card" style={{ width: "100%", maxWidth: 440, padding: 28 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 20 }}>
          <div className="brand-badge">FA</div>
          <div>
            <div style={{ fontWeight: 700, fontSize: 20 }}>FinAudit AI</div>
            <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              Autonomous Financial Document & Audit Platform
            </div>
          </div>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 20 }}>
          <button
            type="button"
            className={`btn ${mode === "login" ? "btn-primary" : ""}`}
            style={{ justifyContent: "center" }}
            onClick={() => navigateMode("login")}
          >
            <Lock size={14} /> Sign In
          </button>
          <button
            type="button"
            className={`btn ${mode === "register" ? "btn-primary" : ""}`}
            style={{ justifyContent: "center" }}
            onClick={() => navigateMode("register")}
          >
            <UserPlus size={14} /> Register
          </button>
        </div>

        {mode === "login" ? (
          <LoginPage
            onAuthenticated={onAuthenticated}
            onSwitchToRegister={() => navigateMode("register")}
          />
        ) : (
          <RegisterPage
            onAuthenticated={onAuthenticated}
            onSwitchToLogin={() => navigateMode("login")}
          />
        )}
      </div>
    </div>
  );
}
