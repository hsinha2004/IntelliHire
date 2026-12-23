import React, { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import { authAPI, errorMessage as errorText } from "../services/api";
import { authStyles } from "./Login";
import { Flap } from "../components/Concourse";

const AuthCard = ({ title, subtitle, error, children, ask = "Remembered it?" }) => (
  <div className="auth-page">
      <div className="auth-form-container">
        <h1 className="auth-band"><Flap value={title} from="" /></h1>
        <div className="auth-form-wrapper">
          <div className="form-header">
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
              {ask}{" "}
              <Link to="/login" className="form-link">Sign in</Link>
            </p>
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
        <div className="error-message" role="status" style={{ color: "var(--cc-green-ink)", background: "var(--cc-tint-green)", borderColor: "rgba(30, 107, 52, 0.35)" }}>
          <CheckCircle2 size={18} />
          <span>{sent} The link works for one hour.</span>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="auth-form">
          <div className="form-group">
            <label htmlFor="email" className="form-label">Email Address</label>
            <input
              type="email" id="email" autoComplete="username" maxLength={254} className="form-input" placeholder="Enter your email"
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

export const ResetPassword = ({ signUp = false }) => {
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [role, setRole] = useState(null); // of the account a sign-up link makes; it cannot be changed later
  const [error, setError] = useState(token ? null : "This link is incomplete. Open the newest one from your email.");
  const [isLoading, setIsLoading] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    if (signUp && token) authAPI.signUpRole(token).then((res) => setRole(res.data.role),
      (err) => setError(errorText(err, "Couldn't check this link. Open the newest one from your email.")));
  }, [signUp, token]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (password !== confirm) return setError("The two passwords don't match.");
    setIsLoading(true);
    setError(null);
    try {
      const res = await (signUp ? authAPI.confirmSignUp : authAPI.resetPassword)(token, password);
      const user = res.data.user;
      localStorage.setItem("token", res.data.access_token);
      localStorage.setItem("user", JSON.stringify(user));
      navigate(user.role === "recruiter" ? "/recruiter" : "/candidate");
    } catch (err) {
      setError(errorText(err, "Could not save the password. Try the link again."));
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <AuthCard error={error} {...(signUp
      ? { title: "Choose a password", subtitle: `Saving it creates your ${role ? `${role} ` : ""}account`, ask: "Already have an account?" }
      : { title: "Choose a new password", subtitle: "This signs you out on every other device" })}>
      {role && (
        <p className="cc-note" style={{ margin: "0 0 16px" }}>
          {role === "recruiter" ? "A recruiter account posts jobs and ranks applicants. Looking for a job yourself?" : "A candidate account matches your resume to jobs. Hiring people instead?"}{" "}
          <Link to="/register" className="form-link">Sign up again with the other role</Link>, because it can't be changed later.
        </p>
      )}
      <form onSubmit={handleSubmit} className="auth-form">
        <div className="form-group">
          <label htmlFor="password" className="form-label">{signUp ? "Password (8+ characters)" : "New password"}</label>
          <input
            type="password" id="password" className="form-input" minLength={8} maxLength={128} autoComplete="new-password"
            value={password} onChange={(e) => setPassword(e.target.value)} required disabled={isLoading || !token}
          />
        </div>
        <div className="form-group">
          <label htmlFor="confirm" className="form-label">Confirm password</label>
          <input
            type="password" id="confirm" className="form-input" minLength={8} maxLength={128} autoComplete="new-password"
            value={confirm} onChange={(e) => setConfirm(e.target.value)} required disabled={isLoading || !token}
          />
        </div>
        <button type="submit" className="btn btn-primary btn-full" disabled={isLoading || !token}>
          {isLoading ? "Saving..." : signUp ? "Create account" : "Save new password"}
        </button>
      </form>
    </AuthCard>
  );
};
