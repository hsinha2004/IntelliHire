import React, { createContext, useContext, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Moon, Sun } from "lucide-react";
import logoImg from "../assets/logo.png";
import "../concourse.css";

const FLAP_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";

/**
 * A value on the board. When it changes, the characters turn over one by one, left to right,
 * passing through a random glyph like a split-flap leaf. Reduced motion: the new value appears at once.
 * Screen readers get the final value only.
 */
export function Flap({ value, cells = false, className = "", from }) {
  const target = String(value ?? "");
  const reduce = useReducedMotion();
  // `from` lets a value flip in on first render (e.g. from "" on page load)
  const [shown, setShown] = useState(from ?? target);
  const shownRef = useRef(from ?? target);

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
    // translate="no": a translated value would stop following the real one (see main.jsx)
    <span className={`flap${cells ? " cells" : ""} ${className}`} translate="no">
      <span className="sr-only">{target}</span>
      <span aria-hidden="true" style={{ display: "inline-flex", gap: cells ? 2 : 0 }}>
        {[...shown].map((ch, i) => <span key={i} className="ch">{ch === " " ? " " : ch}</span>)}
      </span>
    </span>
  );
}

/** Score class on the board: the colour carries the band, the number carries the value. */
export const scoreTone = (s) => (s == null ? "dim" : s >= 75 ? "hi" : s >= 50 ? "mid" : "lo");

const ThemeContext = createContext({ dark: false, toggle: () => {} });

/** Wraps the whole app in the Concourse world and owns light/dark. Saved choice wins; a first visit follows the device. */
export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(() =>
    localStorage.getItem("cc-theme") || (window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const dark = theme === "dark";
  const toggle = () => {
    const next = dark ? "light" : "dark";
    localStorage.setItem("cc-theme", next);
    setTheme(next);
  };
  return (
    <ThemeContext.Provider value={{ dark, toggle }}>
      <div className="cc" data-theme={theme}>{children}</div>
    </ThemeContext.Provider>
  );
}

/** Sun/moon switch, used in every header. */
export function ThemeToggle({ className = "cc-theme" }) {
  const { dark, toggle } = useContext(ThemeContext);
  return (
    <button type="button" className={className} onClick={toggle} aria-pressed={dark} aria-label="Dark mode" title={dark ? "Switch to light mode" : "Switch to dark mode"}>
      <AnimatePresence mode="wait" initial={false}>
        <motion.span key={dark ? "sun" : "moon"} style={{ display: "inline-flex" }}
          initial={{ rotate: -90, opacity: 0 }} animate={{ rotate: 0, opacity: 1 }} exit={{ rotate: 90, opacity: 0 }} transition={{ duration: 0.18 }}>
          {dark ? <Sun size={16} aria-hidden="true" /> : <Moon size={16} aria-hidden="true" />}
        </motion.span>
      </AnimatePresence>
    </button>
  );
}

/** The dashboards' header: brand, section tabs, the signed-in user and sign out. */
export function DashShell({ tabs, active, onChange, userName, children }) {
  const navigate = useNavigate();
  const signOut = () => {
    localStorage.removeItem("token");
    localStorage.removeItem("user");
    navigate("/login");
  };
  // a new tab opens at its top; on a phone the tab strip scrolls, so keep the selected tab in view
  useEffect(() => {
    window.scrollTo(0, 0);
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
    <div className="cc-dash">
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
                {active === t.id && <motion.span className="cc-tab-line" layoutId="cc-tab-line" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
              </button>
            ))}
          </nav>
          <div className="cc-who">
            <button type="button" onClick={() => navigate("/account")} title="Account settings">{userName || "Account"}</button>
            <ThemeToggle />
            <button type="button" onClick={signOut}>Sign out</button>
          </div>
        </div>
      </header>
      <main className="cc-main" role="tabpanel" aria-labelledby={`tab-${active}`}>
        {/* each tab slides in; the previous one fades out first */}
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={active} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}>
            {children}
          </motion.div>
        </AnimatePresence>
      </main>
    </div>
  );
}
