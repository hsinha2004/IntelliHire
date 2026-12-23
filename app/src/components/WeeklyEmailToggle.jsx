import React, { useEffect, useState } from "react";
import { Mail } from "lucide-react";
import { preferencesAPI, errorMessage } from "../services/api";

/** Email switches. Candidates: the Monday email of new live jobs (opt-in) and application updates (on). Recruiters: how often
 * the summary of their jobs comes; there is no email per applicant. */
export default function WeeklyEmailToggle({ role, onNotice }) {
  const [prefs, setPrefs] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    preferencesAPI.get().then((res) => setPrefs(res.data), () => setPrefs("error"));
  }, []);

  if (!prefs) return null;
  if (prefs === "error") return <p className="cc-muted cc-flush">Couldn't load your email choices. Refresh to try again.</p>;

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
  const unavailable = !prefs.email_available && <span style={{ color: "var(--text-muted)" }}>(email isn't set up on this server yet)</span>;

  if (role === "recruiter") return (
    <>
      <label style={row}>
        <Mail size={15} aria-hidden="true" />
        Email me a summary of my jobs
        <select className="form-input" value={prefs.summary_email} disabled={saving} style={{ width: "auto", padding: "6px 10px" }}
          onChange={(e) => save({ summary_email: e.target.value }, (p) => p.summary_email === "off" ? "Summary turned off." : "Saved. You'll get it when there is something new.")}>
          <option value="twice_weekly">Mondays and Thursdays</option>
          <option value="daily">Every day</option>
          <option value="weekly">Every Monday</option>
          <option value="biweekly">Every two weeks</option>
          <option value="off">Never</option>
        </select>
        {unavailable}
      </label>
      <p className="cc-muted acct-note">New applicants, unread replies and people still waiting for an answer, in one email. Nothing is sent when there is no news.</p>
    </>
  );

  return (
    <>
      <label style={row}>
        <input type="checkbox" checked={prefs.weekly_email} disabled={saving || (!prefs.email_available && !prefs.weekly_email)} style={box}
          onChange={(e) => save({ weekly_email: e.target.checked }, (p) => p.pending ? "We emailed you a link. Click it to confirm the weekly email." : p.weekly_email ? "You'll get new matches by email every Monday." : "Weekly job email turned off.")} />
        <Mail size={15} aria-hidden="true" />
        Email me new job matches every Monday
        {unavailable}
        {prefs.pending && <span style={{ color: "var(--text-muted)" }}>(check your inbox to confirm)</span>}
      </label>
      <label style={{ ...row, marginTop: 12 }}>
        <input type="checkbox" checked={prefs.application_emails} disabled={saving} style={box}
          onChange={(e) => save({ application_emails: e.target.checked }, (p) => p.application_emails ? "You'll get an email when your applications change." : "Application emails turned off. Recruiters' own messages still reach you.")} />
        <Mail size={15} aria-hidden="true" />
        Email me about my applications and upcoming interviews
      </label>
    </>
  );
}
