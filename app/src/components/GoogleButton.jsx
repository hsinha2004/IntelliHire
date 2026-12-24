import React, { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { authAPI, errorMessage } from "../services/api";

let gsi; // Google's script, loaded once per page
const loadGsi = () => (gsi ||= new Promise((resolve, reject) => {
  const s = document.createElement("script");
  s.src = "https://accounts.google.com/gsi/client";
  s.onload = resolve;
  s.onerror = () => { gsi = null; reject(); };
  document.head.appendChild(s);
}));

/** "Continue with Google", hidden until the server has a Google client ID. role is for a brand-new account;
    without one (the Login page) the server says to sign up first. */
export default function GoogleButton({ role, onError }) {
  const box = useRef(null);
  const roleRef = useRef(role);
  roleRef.current = role;
  const [clientId, setClientId] = useState("");
  const navigate = useNavigate();

  useEffect(() => {
    loadGsi().catch(() => {}); // while the server answers, not after it; a failure is reported below
    // The page after signing in, fetched while the visitor picks an account.
    import("../pages/CandidateDashboard").catch(() => {});
    import("../pages/RecruiterDashboard").catch(() => {});
    authAPI.config().then((res) => setClientId(res.data.google_client_id), () => {});
  }, []);

  useEffect(() => {
    if (!clientId) return;
    loadGsi().then(() => {
      if (!box.current) return;
      window.google.accounts.id.initialize({
        client_id: clientId,
        callback: async ({ credential }) => {
          try {
            const res = await authAPI.google(credential, roleRef.current);
            localStorage.setItem("token", res.data.access_token);
            localStorage.setItem("user", JSON.stringify(res.data.user));
            navigate(res.data.user.role === "recruiter" ? "/recruiter" : `/candidate${window.location.hash}`);
          } catch (err) {
            onError(errorMessage(err, "Google sign-in failed. Try again."));
          }
        },
      });
      window.google.accounts.id.renderButton(box.current, {
        theme: "outline", size: "large", text: "continue_with", width: Math.min(box.current.offsetWidth || 400, 400),
      });
    }, () => onError("Couldn't load Google sign-in. Check your connection."));
  }, [clientId]);

  if (!clientId) return null;
  return (
    <>
      <p className="auth-or" aria-hidden="true"><span>or</span></p>
      {/* light: in dark mode the browser would paint a white box behind Google's frame */}
      <div ref={box} style={{ minHeight: 44, display: "flex", justifyContent: "center", colorScheme: "light" }} />
      <p style={{ fontSize: 13, textAlign: "center", margin: "8px 0 0", color: "var(--cc-muted)" }}>
        By continuing with Google you agree to the <Link to="/terms" className="form-link">Terms</Link> and <Link to="/privacy" className="form-link">Privacy Policy</Link>, and confirm you are 18 or older.
      </p>
    </>
  );
}
