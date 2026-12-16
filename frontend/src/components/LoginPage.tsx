import { useState } from "react";
import { Eye, EyeOff, Lock, ShieldCheck } from "lucide-react";
import { api } from "../api/client";
import type { AuthUser } from "../types";

interface LoginPageProps {
  onAuthenticated: (user: AuthUser) => void;
  onSwitchToRegister: () => void;
}

export function LoginPage({ onAuthenticated, onSwitchToRegister }: LoginPageProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await api.login({ email: email.trim(), password });
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid email or password");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div>
        <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 4 }}>Sign in to your account</div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
          Access your financial audit dashboard, HITL queue, and AI Financial Assistant.
        </div>
      </div>

      <div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
          Email Address
        </div>
        <input
          className="input"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="you@company.com"
        />
      </div>

      <div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
          Password
        </div>
        <div style={{ position: "relative" }}>
          <input
            className="input"
            type={showPassword ? "text" : "password"}
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Enter your password"
            style={{ paddingRight: 38 }}
          />
          <button
            type="button"
            aria-label={showPassword ? "Hide password" : "Show password"}
            onClick={() => setShowPassword((v) => !v)}
            style={{
              position: "absolute",
              right: 10,
              top: "50%",
              transform: "translateY(-50%)",
              background: "transparent",
              border: "none",
              color: "var(--text-secondary)",
              cursor: "pointer",
              padding: 2,
              display: "grid",
              placeItems: "center",
            }}
          >
            {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        </div>
      </div>

      {error && (
        <div
          style={{
            padding: "9px 12px",
            borderRadius: 8,
            background: "rgba(244,63,94,0.14)",
            color: "#fb7185",
            fontSize: 13,
          }}
        >
          {error}
        </div>
      )}

      <button
        className="btn btn-primary"
        type="submit"
        disabled={loading}
        style={{ justifyContent: "center", marginTop: 4 }}
      >
        {loading ? <Lock size={15} /> : <ShieldCheck size={15} />}
        {loading ? "Signing in..." : "Sign In"}
      </button>

      <div style={{ textAlign: "center", fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
        Don&apos;t have an account?{" "}
        <button
          type="button"
          onClick={onSwitchToRegister}
          style={{
            background: "none",
            border: "none",
            color: "var(--accent-cyan)",
            cursor: "pointer",
            fontWeight: 600,
            padding: 0,
          }}
        >
          Create an account
        </button>
      </div>
    </form>
  );
}

