import React, { useState } from "react";
import { Link } from "react-router-dom";
import { Flap } from "../components/Concourse";
import { authStyles } from "./Login";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import { authAPI, errorMessage as errorText } from "../services/api";
import GoogleButton from "../components/GoogleButton";

const Register = () => {
  const [formData, setFormData] = useState({
    name: "",
    email: "",
    role: "candidate",
  });
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const [sent, setSent] = useState(null);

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
      const response = await authAPI.register({
        name: formData.name,
        email: formData.email,
        role: formData.role,
      });
      setSent(response.data.message);
    } catch (err) {
      setError(errorText(err, "Couldn't send the sign-up email. Check the address and try again."));
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="auth-page">


        {/* Right Side - Form */}
        <div className="auth-form-container">
          <h1 className="auth-band"><Flap value="Create account" from="" /></h1>
          <div className="auth-form-wrapper">
            <div className="form-header">
              <p>We'll email you a link to choose your password</p>
            </div>

            {error && (
              <div className="error-message" role="alert">
                <AlertCircle size={18} />
                <span>{error}</span>
              </div>
            )}

            {sent ? (
              <div className="error-message" role="status" style={{ color: "var(--cc-green-ink)", background: "var(--cc-tint-green)", borderColor: "rgba(30, 107, 52, 0.35)" }}>
                <CheckCircle2 size={18} />
                <span>{sent}</span>
              </div>
            ) : (<>
            <form onSubmit={handleSubmit} className="auth-form">
              {/* Role Selection */}
              <div className="form-group">
                <label className="form-label">I am a</label>
                <div className="role-selection">
                  <label 
                    className={`role-option ${formData.role === "candidate" ? "active" : ""}`}
                  >
                    <input
                      type="radio"
                      name="role"
                      value="candidate"
                      checked={formData.role === "candidate"}
                      onChange={handleChange}
                      disabled={isLoading}
                    />
                    <span>Candidate</span>
                  </label>
                  <label 
                    className={`role-option ${formData.role === "recruiter" ? "active" : ""}`}
                  >
                    <input
                      type="radio"
                      name="role"
                      value="recruiter"
                      checked={formData.role === "recruiter"}
                      onChange={handleChange}
                      disabled={isLoading}
                    />
                    <span>Recruiter</span>
                  </label>
                </div>
              </div>

              <div className="form-group">
                <label htmlFor="name" className="form-label">
                  Full Name
                </label>
                <div className="input-wrapper">
                  <input
                    type="text"
                    id="name"
                    autoComplete="name"
                    name="name"
                    value={formData.name}
                    onChange={handleChange}
                    placeholder="Enter your full name"
                    className="form-input"
                    required
                    maxLength={100}
                    pattern=".*\S.*"
                    title="Your name"
                    disabled={isLoading}
                  />
                </div>
              </div>

              <div className="form-group">
                <label htmlFor="email" className="form-label">
                  Email Address
                </label>
                <div className="input-wrapper">
                  <input
                    type="email"
                    id="email"
                    autoComplete="email"
                    name="email"
                    value={formData.email}
                    onChange={handleChange}
                    placeholder="Enter your email"
                    className="form-input"
                    required
                    maxLength={254}
                    disabled={isLoading}
                  />
                </div>
              </div>

              <div>
                <label className="terms-checkbox">
                  <input type="checkbox" required disabled={isLoading} />
                  <span>
                    I agree to the{" "}
                    <Link to="/terms" target="_blank" className="form-link">Terms of Service</Link>
                    {" "}and{" "}
                    <Link to="/privacy" target="_blank" className="form-link">Privacy Policy</Link>, and I am 18 or older
                  </span>
                </label>
              </div>

              <button
                type="submit"
                className="btn btn-primary btn-full"
                disabled={isLoading}
              >
                {isLoading ? (
                  <>
                    <span className="spinner"></span>
                    Sending...
                  </>
                ) : (
                    "Create Account"
                )}
              </button>
            </form>
            <GoogleButton role={formData.role} onError={setError} />
            </>)}

            <div className="form-footer">
              <p>
                Already have an account?{" "}
                <Link to="/login" className="form-link">
                  Sign in
                </Link>
              </p>
            </div>
          </div>
        </div>

      <style>{authStyles}</style>
    </div>
  );
};

export default Register;
