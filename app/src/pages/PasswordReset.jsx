import React, { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import { authAPI } from "../services/api";
import { authStyles } from "./Login";

const errorText = (err, fallback) => {
  const detail = err.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
};

const AuthCard = ({ title, subtitle, error, children }) => (
  <div className="auth-page">
    <div className="auth-container">
      <div className="auth-form-container">
        <div className="auth-form-wrapper">
          <div className="form-header">
            <h2>{title}</h2>
            <p>{subtitle}</p>
          </div>
          {error && (
            <div className="error-message" role="alert">
              <AlertCircle size={18} />
              <span>{error}</span>
            </div>
          )}
          {children}
          <div className="form-footer">
            <p>
              Remembered it?{" "}
              <Link to="/login" className="form-link">Sign in</Link>
            </p>
          </div>
        </div>
      </div>
    </div>
    <style>{authStyles}</style>
  </div>
);

export const ForgotPassword = () => {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(null);
  const [error, setError] = useState(null);
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setIsLoading(true);
    setError(null);
    try {
      const res = await authAPI.forgotPassword(email);
      setSent(res.data.message);
    } catch (err) {
      setError(errorText(err, "Could not send the reset email. Please try again."));
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <AuthCard title="Reset password" subtitle="We'll email you a link to choose a new password" error={error}>
      {sent ? (
        <div className="error-message" role="status" style={{ color: "var(--success)", background: "rgba(22,163,74,0.06)", borderColor: "rgba(22,163,74,0.2)" }}>
          <CheckCircle2 size={18} />
          <span>{sent} The link works for one hour.</span>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="auth-form">
          <div className="form-group">
            <label htmlFor="email" className="form-label">Email Address</label>
            <input
              type="email" id="email" className="form-input" placeholder="Enter your email"
              value={email} onChange={(e) => setEmail(e.target.value)} required disabled={isLoading}
            />
          </div>
          <button type="submit" className="btn btn-primary btn-full" disabled={isLoading}>
            {isLoading ? "Sending..." : "Send reset link"}
          </button>
        </form>
      )}
    </AuthCard>
  );
};

export const ResetPassword = () => {
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState(token ? null : "This reset link is incomplete. Request a new one.");
  const [isLoading, setIsLoading] = useState(false);
  const navigate = useNavigate();

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (password !== confirm) return setError("The two passwords don't match.");
    setIsLoading(true);
    setError(null);
    try {
      const res = await authAPI.resetPassword(token, password);
      const user = res.data.user;
      localStorage.setItem("token", res.data.access_token);
      localStorage.setItem("user", JSON.stringify(user));
      navigate(user.role === "recruiter" ? "/recruiter" : "/candidate");
    } catch (err) {
      setError(errorText(err, "Could not reset the password. Request a new link."));
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <AuthCard title="Choose a new password" subtitle="This signs you out on every other device" error={error}>
      <form onSubmit={handleSubmit} className="auth-form">
        <div className="form-group">
          <label htmlFor="password" className="form-label">New password</label>
          <input
            type="password" id="password" className="form-input" minLength={6} autoComplete="new-password"
            value={password} onChange={(e) => setPassword(e.target.value)} required disabled={isLoading || !token}
          />
        </div>
        <div className="form-group">
          <label htmlFor="confirm" className="form-label">Confirm password</label>
          <input
            type="password" id="confirm" className="form-input" minLength={6} autoComplete="new-password"
            value={confirm} onChange={(e) => setConfirm(e.target.value)} required disabled={isLoading || !token}
          />
        </div>
        <button type="submit" className="btn btn-primary btn-full" disabled={isLoading || !token}>
          {isLoading ? "Saving..." : "Save new password"}
        </button>
      </form>
    </AuthCard>
  );
};
