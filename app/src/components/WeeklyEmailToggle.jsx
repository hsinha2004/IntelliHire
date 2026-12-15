import React, { useEffect, useState } from "react";
import { Mail } from "lucide-react";
import { preferencesAPI, errorMessage } from "../services/api";

/** Opt-in switch for the Monday email of new live jobs ranked against the user's resume. */
export default function WeeklyEmailToggle({ onNotice }) {
  const [prefs, setPrefs] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    preferencesAPI.get().then((res) => setPrefs(res.data), () => setPrefs(null));
  }, []);

  if (!prefs) return null;

  const toggle = async (e) => {
    const weekly_email = e.target.checked;
    setSaving(true);
    try {
      const res = await preferencesAPI.set({ weekly_email });
      setPrefs(res.data);
      onNotice({ type: "success", text: res.data.pending ? "We emailed you a link. Click it to confirm the weekly email." : res.data.weekly_email ? "You'll get new matches by email every Monday." : "Weekly job email turned off." });
    } catch (err) {
      onNotice({ type: "error", text: errorMessage(err, "Couldn't save that. Try again.") });
    } finally {
      setSaving(false);
    }
  };

  return (
    <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.875rem", color: "var(--text-secondary)", cursor: "pointer", marginBottom: "1rem" }}>
      <input type="checkbox" checked={prefs.weekly_email} onChange={toggle} disabled={saving || (!prefs.email_available && !prefs.weekly_email)}
        style={{ width: 16, height: 16, accentColor: "var(--primary)" }} />
      <Mail size={15} aria-hidden="true" />
      Email me new job matches every Monday
      {!prefs.email_available && <span style={{ color: "var(--text-muted)" }}>(email isn't set up on this server yet)</span>}
      {prefs.pending && <span style={{ color: "var(--text-muted)" }}>(check your inbox to confirm)</span>}
    </label>
  );
}
