import React, { useEffect, useState } from "react";
import { Mail } from "lucide-react";
import { preferencesAPI, errorMessage } from "../services/api";

/** Candidate email switches: the Monday email of new live jobs (opt-in), and application updates (on by default). */
export default function WeeklyEmailToggle({ onNotice }) {
  const [prefs, setPrefs] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    preferencesAPI.get().then((res) => setPrefs(res.data), () => setPrefs(null));
  }, []);

  if (!prefs) return null;

  const save = async (change, done) => {
    setSaving(true);
    try {
      const res = await preferencesAPI.set(change);
      setPrefs(res.data);
      onNotice({ type: "success", text: done(res.data) });
    } catch (err) {
      onNotice({ type: "error", text: errorMessage(err, "Couldn't save that. Try again.") });
    } finally {
      setSaving(false);
    }
  };
  const row = { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, fontSize: "0.875rem", color: "var(--text-secondary)", cursor: "pointer" };
  const box = { width: 16, height: 16, accentColor: "var(--primary)" };

  return (
    <>
      <label style={row}>
        <input type="checkbox" checked={prefs.weekly_email} disabled={saving || (!prefs.email_available && !prefs.weekly_email)} style={box}
          onChange={(e) => save({ weekly_email: e.target.checked }, (p) => p.pending ? "We emailed you a link. Click it to confirm the weekly email." : p.weekly_email ? "You'll get new matches by email every Monday." : "Weekly job email turned off.")} />
        <Mail size={15} aria-hidden="true" />
        Email me new job matches every Monday
        {!prefs.email_available && <span style={{ color: "var(--text-muted)" }}>(email isn't set up on this server yet)</span>}
        {prefs.pending && <span style={{ color: "var(--text-muted)" }}>(check your inbox to confirm)</span>}
      </label>
      <label style={{ ...row, marginTop: 12 }}>
        <input type="checkbox" checked={prefs.application_emails} disabled={saving} style={box}
          onChange={(e) => save({ application_emails: e.target.checked }, (p) => p.application_emails ? "You'll get an email when your applications change." : "Application emails turned off. Recruiters' own messages still reach you.")} />
        <Mail size={15} aria-hidden="true" />
        Email me when I apply on IntelliHire and when a recruiter updates my application
      </label>
    </>
  );
}
