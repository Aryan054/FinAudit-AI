import { useState } from "react";
import { Eye, EyeOff, UserPlus } from "lucide-react";
import { api } from "../api/client";
import type { AuthUser } from "../types";

interface RegisterPageProps {
  onAuthenticated: (user: AuthUser) => void;
  onSwitchToLogin: () => void;
}

export function RegisterPage({ onAuthenticated, onSwitchToLogin }: RegisterPageProps) {
  const [name, setName] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (password.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setLoading(true);
    try {
      const res = await api.register({
        name: name.trim(),
        email: email.trim(),
        password,
        company_name: companyName.trim() || undefined,
      });
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div>
        <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 4 }}>Create your FinAudit AI account</div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
          Provision an isolated workspace for your invoices, vendors, and audit analytics.
        </div>
      </div>

      <div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
          Full Name
        </div>
        <input
          className="input"
          autoComplete="name"
          required
          minLength={2}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Priya Sharma"
        />
      </div>

      <div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
          Company / Organization Name (optional)
        </div>
        <input
          className="input"
          autoComplete="organization"
          value={companyName}
          onChange={(e) => setCompanyName(e.target.value)}
          placeholder="Acme Finance Pvt Ltd"
        />
      </div>

      <div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
          Work Email Address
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
          Password (min 8 characters)
        </div>
        <div style={{ position: "relative" }}>
          <input
            className="input"
            type={showPassword ? "text" : "password"}
            autoComplete="new-password"
            required
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Create a strong password"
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

      <div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
          Confirm Password
        </div>
        <input
          className="input"
          type={showPassword ? "text" : "password"}
          autoComplete="new-password"
          required
          minLength={8}
          value={confirmPassword}
          onChange={(e) => setConfirmPassword(e.target.value)}
          placeholder="Re-enter your password"
        />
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
        <UserPlus size={15} />
        {loading ? "Creating Account..." : "Create Account"}
      </button>

      <div style={{ textAlign: "center", fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
        Already have an account?{" "}
        <button
          type="button"
          onClick={onSwitchToLogin}
          style={{
            background: "none",
            border: "none",
            color: "var(--accent-cyan)",
            cursor: "pointer",
            fontWeight: 600,
            padding: 0,
          }}
        >
          Sign in
        </button>
      </div>
    </form>
  );
}

