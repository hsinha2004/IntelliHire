import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, AlertTriangle, X } from "lucide-react";

/** Non-blocking message at the bottom of the screen.
 *  notice = { type: "success" | "error", text, action?: { label, onClick }, ms?: how long it stays } or null.
 *  For a countdown, text is (secondsLeft) => string and until is the time (ms since 1970) it counts down to. */
export function Notice({ notice, onClose }) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(onClose, notice.ms || (notice.type === "error" ? 8000 : 5000));
    const ticker = notice.until && setInterval(() => tick((t) => t + 1), 500); // redraws the seconds left
    return () => { clearTimeout(timer); clearInterval(ticker); };
  }, [notice]); // onClose only clears the notice, so a new function each render must not restart the timer

  const isError = notice?.type === "error";
  const text = typeof notice?.text === "function" ? notice.text(Math.max(1, Math.ceil((notice.until - Date.now()) / 1000))) : notice?.text;
  return (
    <div aria-live="polite" style={{ position: "fixed", left: "50%", bottom: 24, transform: "translateX(-50%)", zIndex: 1100, width: "min(440px, calc(100vw - 32px))" }}>
      <AnimatePresence>
        {notice && (
          <motion.div
            key={notice.until || notice.text}
            role={isError ? "alert" : "status"}
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 12 }}
            transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}
            style={{
              display: "flex", alignItems: "flex-start", gap: 10, padding: "12px 14px",
              background: "var(--bg-card)", color: "var(--text-primary)", borderRadius: 12,
              border: `1px solid ${isError ? "rgba(179,38,30,0.35)" : "rgba(30,107,52,0.35)"}`,
              boxShadow: "0 12px 32px rgba(0,0,0,0.12)", fontSize: 14, lineHeight: 1.5,
            }}
          >
            {isError
              ? <AlertTriangle size={18} color="var(--cc-red)" style={{ flexShrink: 0, marginTop: 1 }} />
              : <CheckCircle2 size={18} color="var(--cc-green-ink)" style={{ flexShrink: 0, marginTop: 1 }} />}
            <span style={{ flex: 1 }}>{text}</span>
            {notice.action && (
              <button type="button" className="btn btn-secondary btn-sm" style={{ margin: "-4px 0" }}
                onClick={() => { onClose(); notice.action.onClick(); }}>{notice.action.label}</button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Dismiss"
              style={{ display: "grid", placeItems: "center", width: 28, height: 28, margin: "-4px -6px -4px 0", border: "none", background: "transparent", color: "var(--text-secondary)", borderRadius: 6, cursor: "pointer" }}
            >
              <X size={16} />
            </button>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
