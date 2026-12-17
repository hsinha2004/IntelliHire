import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Eye, EyeOff, AlertCircle } from "lucide-react";
import { authAPI } from "../services/api";
import { Flap } from "../components/Concourse";
import GoogleButton from "../components/GoogleButton";

// Shared with the password reset pages.
export const authStyles = `
  .auth-page { min-height: calc(100vh - 64px); display: flex; align-items: flex-start; justify-content: center; padding: 56px 16px 64px; }
  .auth-form-container { width: 100%; max-width: 460px; background: var(--cc-panel); border: 1px solid var(--cc-line); border-radius: 10px; overflow: hidden; animation: cc-rise 0.4s cubic-bezier(0.16, 1, 0.3, 1) both; }
  .auth-band { margin: 0; font-size: var(--fs-2xl); line-height: 1.1; background: var(--cc-board); padding: 18px 22px; border-bottom: 6px solid var(--cc-steel); }
  .auth-band .flap { display: block; font: 700 30px/1.1 var(--cc-cond); letter-spacing: 0.04em; color: var(--cc-letter); text-transform: uppercase; }
  .auth-form-wrapper { padding: 24px 28px 28px; }
  .form-header { margin-bottom: 20px; }
  .form-header p { margin: 0; color: var(--cc-muted); font-size: var(--fs-md); }
  .error-message { display: flex; align-items: center; gap: 8px; padding: 12px 14px; background: var(--cc-tint-red); border: 1px solid rgba(179, 38, 30, 0.3); border-radius: 6px; color: var(--cc-red); font-size: 14px; margin-bottom: 18px; }
  .auth-form { display: flex; flex-direction: column; gap: 18px; }
  .auth-form .form-group { margin: 0; }
  .input-wrapper { position: relative; }
  .password-toggle { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); background: none; border: none; color: var(--cc-muted); cursor: pointer; padding: 6px; display: flex; border-radius: 4px; }
  .password-toggle:hover { color: var(--cc-ink); }
  .form-options { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: 14px; flex-wrap: wrap; }
  .remember-me, .terms-checkbox { display: flex; align-items: flex-start; gap: 8px; color: var(--cc-ink-2); cursor: pointer; font-size: 14px; }
  .remember-me input, .terms-checkbox input { width: 16px; height: 16px; margin-top: 2px; accent-color: var(--cc-ink); flex-shrink: 0; }
  .forgot-password, .form-link { color: var(--cc-ink); font-weight: 600; text-decoration: underline; text-decoration-color: var(--cc-amber); text-decoration-thickness: 2px; text-underline-offset: 3px; }
  .forgot-password:hover, .form-link:hover { text-decoration-color: var(--cc-ink); }
  .btn-full { width: 100%; padding-top: 12px; padding-bottom: 12px; }
  .auth-or { display: flex; align-items: center; gap: 12px; margin: 18px 0 14px; color: var(--cc-muted); font-size: 13px; }
  .auth-or::before, .auth-or::after { content: ""; flex: 1; border-top: 1px solid var(--cc-line); }
  .form-footer { margin-top: 22px; padding-top: 18px; border-top: 1px solid var(--cc-line); }
  .form-footer p { margin: 0; color: var(--cc-muted); font-size: 14px; }
  .role-selection { display: flex; gap: 4px; background: var(--bg-secondary); padding: 4px; border-radius: 6px; }
  .role-option { position: relative; flex: 1; display: flex; justify-content: center; padding: 9px 12px; border-radius: 4px; cursor: pointer; font: 600 15px/1 var(--cc-cond); letter-spacing: 0.06em; text-transform: uppercase; color: var(--cc-muted); transition: background-color 0.15s ease, color 0.15s ease; }
  .role-option input { position: absolute; opacity: 0; inset: 0; margin: 0; cursor: pointer; }
  .role-option.active { background: var(--cc-panel); color: var(--cc-ink); box-shadow: var(--shadow-sm); }
  .role-option:focus-within { outline: 2px solid var(--cc-ink); outline-offset: 2px; }
  .form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  @media (max-width: 520px) {
    .auth-page { padding: 24px 12px 40px; }
    .auth-form-wrapper { padding: 20px 18px 22px; }
    .form-row { grid-template-columns: 1fr; }
  }
`;

const Login = () => {
  const [formData, setFormData] = useState({
    email: "",
    password: "",
  });
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const navigate = useNavigate();

  const handleChange = (e) => {
    setFormData({
      ...formData,
      [e.target.name]: e.target.value,
    });
    setError(null);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setIsLoading(true);
    setError(null);

    try {
      const response = await authAPI.login(formData.email, formData.password);
      
      // Save token and user data
      const user = response.data.user;
      localStorage.setItem("token", response.data.access_token);
      localStorage.setItem("user", JSON.stringify(user));

      // Redirect based on role
      if (user.role === "candidate") {
        navigate("/candidate");
      } else if (user.role === "recruiter") {
        navigate("/recruiter");
      } else {
        navigate("/");
      }
    } catch (err) {
      console.error("Login error:", err);
      setError(
        err.response?.data?.detail || 
        err.message ||
        "Invalid email or password. Please try again."
      );
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="auth-page">
        <div className="auth-form-container">
          <h1 className="auth-band"><Flap value="Sign in" from="" /></h1>
          <div className="auth-form-wrapper">
            <div className="form-header">
              <p>Enter your credentials to access your account</p>
            </div>

            {error && (
              <div className="error-message" role="alert">
                <AlertCircle size={18} />
                <span>{error}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="auth-form">
              <div className="form-group">
                <label htmlFor="email" className="form-label">
                  Email Address
                </label>
                <div className="input-wrapper">
                  <input
                    type="email"
                    id="email"
                    name="email"
                    value={formData.email}
                    onChange={handleChange}
                    placeholder="Enter your email"
                    className="form-input"
                    required
                    disabled={isLoading}
                  />
                </div>
              </div>

              <div className="form-group">
                <label htmlFor="password" className="form-label">
                  Password
                </label>
                <div className="input-wrapper">
                  <input
                    type={showPassword ? "text" : "password"}
                    id="password"
                    name="password"
                    value={formData.password}
                    onChange={handleChange}
                    placeholder="Enter your password"
                    className="form-input"
                    required
                    disabled={isLoading}
                  />
                  <button
                    type="button"
                    className="password-toggle"
                    onClick={() => setShowPassword(!showPassword)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    disabled={isLoading}
                  >
                    {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                </div>
              </div>

              <div className="form-options">
                <label className="remember-me">
                  <input type="checkbox" disabled={isLoading} />
                  <span>Remember me</span>
                </label>
                <Link to="/forgot-password" className="forgot-password">
                  Forgot password?
                </Link>
              </div>

              <button
                type="submit"
                className="btn btn-primary btn-full"
                disabled={isLoading}
              >
                {isLoading ? (
                  <>
                    <span className="spinner"></span>
                    Signing in...
                  </>
                ) : (
                    "Sign In"
                )}
              </button>
            </form>
            <GoogleButton onError={setError} />

            <div className="form-footer">
              <p>
                Don't have an account?{" "}
                <Link to="/register" className="form-link">
                  Create one
                </Link>
              </p>
            </div>
          </div>
        </div>

      <style>{authStyles}</style>
    </div>
  );
};

export default Login;
