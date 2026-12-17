import React, { useState, useEffect } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { Menu, X } from "lucide-react";
import { ThemeToggle } from "./Concourse";
import logoImg from "../assets/logo.png";

/** Header for the public pages (landing, sign in, register). The dashboards draw their own (DashShell). */
const Navbar = () => {
  const [user, setUser] = useState(null);
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    setOpen(false);
    try {
      setUser(localStorage.getItem("token") ? JSON.parse(localStorage.getItem("user") || "null") : null);
    } catch {
      setUser(null);
    }
  }, [location]);

  const signOut = () => {
    localStorage.removeItem("token");
    localStorage.removeItem("user");
    setUser(null);
    navigate("/login");
  };

  if (/^\/(candidate|recruiter|account)/.test(location.pathname)) return null;

  const dashboard = user?.role === "recruiter" ? "/recruiter" : user?.role === "candidate" ? "/candidate" : null;
  const links = (
    <>
      {dashboard ? (
        <>
          <NavLink to={dashboard} className="cc-nav-link">Dashboard</NavLink>
          <button type="button" className="cc-nav-link" onClick={signOut}>Sign out</button>
        </>
      ) : (
        <>
          <NavLink to="/login" className="cc-nav-link">Sign in</NavLink>
          <Link to="/register" className="btn btn-primary btn-sm cc-nav-cta">Create account</Link>
        </>
      )}
    </>
  );

  return (
    <header className="cc-nav">
      <div className="cc-nav-in">
        <Link to="/" className="cc-brand"><img src={logoImg} alt="" />IntelliHire</Link>
        <nav className="cc-nav-links" aria-label="Main">{links}<ThemeToggle /></nav>
        <div className="cc-nav-phone">
          <ThemeToggle />
          <button type="button" className="cc-theme" onClick={() => setOpen(!open)} aria-label={open ? "Close menu" : "Open menu"} aria-expanded={open} aria-controls="cc-nav-menu">
            {open ? <X size={18} aria-hidden="true" /> : <Menu size={18} aria-hidden="true" />}
          </button>
        </div>
      </div>
      {open && <nav id="cc-nav-menu" className="cc-nav-menu" aria-label="Main">{links}</nav>}
    </header>
  );
};

export default Navbar;
