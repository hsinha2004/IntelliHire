import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useReducedMotion } from "framer-motion";
import { Moon, Sun } from "lucide-react";
import logoImg from "../assets/logo.png";
import "../concourse.css";

const FLAP_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";

/**
 * A value on the board. When it changes, the characters turn over one by one, left to right,
 * passing through a random glyph like a split-flap leaf. Reduced motion: the new value appears at once.
 * Screen readers get the final value only.
 */
export function Flap({ value, cells = false, className = "" }) {
  const target = String(value ?? "");
  const reduce = useReducedMotion();
  const [shown, setShown] = useState(target);
  const shownRef = useRef(target);

  useEffect(() => {
    const from = shownRef.current;
    if (reduce || from === target) {
      shownRef.current = target;
      setShown(target);
      return undefined;
    }
    const len = Math.max(from.length, target.length);
    let i = 0;
    const id = setInterval(() => {
      i += 1;
      const passing = i < len ? FLAP_GLYPHS[Math.floor(Math.random() * FLAP_GLYPHS.length)] : "";
      const next = (target.slice(0, i) + passing + from.slice(i + 1)).slice(0, Math.max(len, 1));
      shownRef.current = i >= len ? target : next;
      setShown(shownRef.current);
      if (i >= len) clearInterval(id);
    }, 45);
    return () => { clearInterval(id); shownRef.current = target; };
  }, [target, reduce]);

  return (
    <span className={`flap${cells ? " cells" : ""} ${className}`}>
      <span className="sr-only">{target}</span>
      <span aria-hidden="true" style={{ display: "inline-flex", gap: cells ? 2 : 0 }}>
        {[...shown].map((ch, i) => <span key={i} className="ch">{ch === " " ? " " : ch}</span>)}
      </span>
    </span>
  );
}

/** Score class on the board: the colour carries the band, the number carries the value. */
export const scoreTone = (s) => (s == null ? "dim" : s >= 75 ? "hi" : s >= 50 ? "mid" : "lo");

/** The dashboards' header: brand, section tabs, the signed-in user and sign out. */
export function DashShell({ tabs, active, onChange, userName, children }) {
  const navigate = useNavigate();
  // saved choice wins; first visit follows the device setting
  const [theme, setTheme] = useState(() =>
    localStorage.getItem("cc-theme") || (window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const dark = theme === "dark";
  const toggleTheme = () => {
    const next = dark ? "light" : "dark";
    localStorage.setItem("cc-theme", next);
    setTheme(next);
  };
  const signOut = () => {
    localStorage.removeItem("token");
    localStorage.removeItem("user");
    navigate("/login");
  };
  // on a phone the tab strip scrolls; keep the selected tab in view
  useEffect(() => {
    document.getElementById(`tab-${active}`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [active]);
  // arrow keys move between tabs, as a tablist should
  const onKey = (e) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const live = tabs.filter((t) => !t.disabled);
    const at = live.findIndex((t) => t.id === active);
    const next = live[(at + (e.key === "ArrowRight" ? 1 : -1) + live.length) % live.length];
    onChange(next.id);
    document.getElementById(`tab-${next.id}`)?.focus();
  };

  return (
    <div className="cc" data-theme={theme}>
      <header className="cc-top">
        <div className="cc-top-in">
          <a className="cc-brand" href="/"><img src={logoImg} alt="" />IntelliHire</a>
          <nav className="cc-tabs" role="tablist" aria-label="Dashboard sections" onKeyDown={onKey}>
            {tabs.map((t) => (
              <button
                key={t.id}
                id={`tab-${t.id}`}
                role="tab"
                type="button"
                className="cc-tab"
                aria-selected={active === t.id}
                tabIndex={active === t.id ? 0 : -1}
                disabled={t.disabled}
                title={t.disabled ? t.why : undefined}
                onClick={() => onChange(t.id)}
              >
                {t.label}
              </button>
            ))}
          </nav>
          <div className="cc-who">
            <span>{userName}</span>
            <button type="button" className="cc-theme" onClick={toggleTheme} aria-pressed={dark} aria-label="Dark mode" title={dark ? "Switch to light mode" : "Switch to dark mode"}>
              {dark ? <Sun size={16} aria-hidden="true" /> : <Moon size={16} aria-hidden="true" />}
            </button>
            <button type="button" onClick={signOut}>Sign out</button>
          </div>
        </div>
      </header>
      <main className="cc-main" role="tabpanel" aria-labelledby={`tab-${active}`}>{children}</main>
    </div>
  );
}
