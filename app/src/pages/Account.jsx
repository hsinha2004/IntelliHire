import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { accountAPI, errorMessage } from "../services/api";
import { DashShell } from "../components/Concourse";
import { Notice } from "../components/Notice";
import WeeklyEmailToggle from "../components/WeeklyEmailToggle";

export default function Account() {
  const navigate = useNavigate();
  const [me, setMe] = useState(null);
  const [name, setName] = useState("");
  const [pw, setPw] = useState({ current: "", next: "" });
  const [mail, setMail] = useState({ email: "", password: "", sent: null }); // sent: the server's answer
  const [confirmEmail, setConfirmEmail] = useState("");
  const [deletePw, setDeletePw] = useState("");
  const [busy, setBusy] = useState(null); // which form is saving
  const [notice, setNotice] = useState(null);

  useEffect(() => {
    accountAPI.get().then((res) => { setMe(res.data); setName(res.data.name); },
      () => setNotice({ type: "error", text: "Couldn't load your account. Refresh to try again." }));
  }, []);

  const home = me?.role === "recruiter" ? "/recruiter" : "/candidate";
  const run = async (which, fn, ok) => {
    setBusy(which);
    try {
      await fn();
      if (ok) setNotice({ type: "success", text: ok });
    } catch (err) {
      setNotice({ type: "error", text: errorMessage(err, "Couldn't save that. Try again.") });
    } finally {
      setBusy(null);
    }
  };

  const saveName = (e) => {
    e.preventDefault();
    run("name", async () => {
      const res = await accountAPI.rename(name);
      setMe((m) => ({ ...m, name: res.data.name }));
      const stored = JSON.parse(localStorage.getItem("user") || "{}");
      localStorage.setItem("user", JSON.stringify({ ...stored, name: res.data.name }));
    }, "Name saved.");
  };

  const savePassword = (e) => {
    e.preventDefault();
    run("password", async () => {
      const res = await accountAPI.changePassword(pw.current || null, pw.next);
      localStorage.setItem("token", res.data.access_token); // the old token is now signed out, like every other device
      setPw({ current: "", next: "" });
      setMe((m) => ({ ...m, has_password: true }));
    }, me.has_password ? "Password changed. Other devices are signed out." : "Password set. You can now sign in with it too.");
  };

  const changeEmail = (e) => {
    e.preventDefault();
    run("email", async () => {
      const res = await accountAPI.changeEmail(mail.email, mail.password);
      setMail({ email: "", password: "", sent: res.data.message });
    });
  };

  const signOutEverywhere = () => run("everywhere", async () => {
    await accountAPI.signOutEverywhere(); // this session ends too
    localStorage.removeItem("token");
    localStorage.removeItem("user");
    navigate("/login", { replace: true });
  });

  const deleteAccount = (e) => {
    e.preventDefault();
    run("delete", async () => {
      await accountAPI.remove(confirmEmail, deletePw || null);
      localStorage.removeItem("token");
      localStorage.removeItem("user");
      navigate("/", { replace: true });
    });
  };

  return (
    <DashShell tabs={[{ id: "back", label: "← Dashboard" }, { id: "account", label: "Account" }]} active="account"
      onChange={(id) => id === "back" && navigate(home)} userName={me?.name}>
      <div className="cc-title"><div><h1>Account</h1><p>{me ? me.email : "Loading…"}</p></div></div>

      {me && (
        <div className="acct">
          <section className="cc-panel" aria-labelledby="profile-h">
            <h2 id="profile-h">Profile</h2>
            <form onSubmit={saveName}>
              <label htmlFor="acct-name" className="form-label">Name</label>
              <div className="acct-row">
                <input id="acct-name" className="form-input" value={name} maxLength={100} required onChange={(e) => setName(e.target.value)} />
                <button className="btn btn-secondary" disabled={busy === "name" || !name.trim() || name.trim() === me.name}>Save</button>
              </div>
            </form>
          </section>

          <section className="cc-panel" aria-labelledby="mail-h">
            <h2 id="mail-h">Change email</h2>
            <p className="acct-note" style={{ margin: "0 0 14px" }}>You sign in with {me.email}.</p>
            {!me.has_password ? <p className="cc-muted acct-note">Set a password first: Google sign-in belongs to your old address.</p>
              : mail.sent ? <p className="acct-note" role="status">{mail.sent}</p> : (
              <form onSubmit={changeEmail} className="acct-stack">
                <div>
                  <label htmlFor="acct-mail" className="form-label">New email</label>
                  <input id="acct-mail" type="email" autoComplete="email" className="form-input" required maxLength={254}
                    value={mail.email} onChange={(e) => setMail({ ...mail, email: e.target.value })} />
                </div>
                <div>
                  <label htmlFor="acct-mail-pw" className="form-label">Your password</label>
                  <input id="acct-mail-pw" type="password" autoComplete="current-password" className="form-input" required maxLength={128}
                    value={mail.password} onChange={(e) => setMail({ ...mail, password: e.target.value })} />
                </div>
                <div><button className="btn btn-secondary" disabled={busy === "email"}>{busy === "email" ? "Sending…" : "Send confirmation link"}</button></div>
                {me.google_linked && <p className="cc-muted acct-note">After the change you sign in with your password. Google sign-in stops until you link it again.</p>}
              </form>
            )}
          </section>

          <section className="cc-panel" aria-labelledby="pw-h">
            <h2 id="pw-h">{me.has_password ? "Change password" : "Set a password"}</h2>
            <form onSubmit={savePassword} className="acct-stack">
              {me.has_password && (
                <div>
                  <label htmlFor="acct-cur" className="form-label">Current password</label>
                  <input id="acct-cur" type="password" autoComplete="current-password" className="form-input" required maxLength={128}
                    value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
                </div>
              )}
              <div>
                <label htmlFor="acct-new" className="form-label">New password</label>
                <input id="acct-new" type="password" autoComplete="new-password" className="form-input" required minLength={8} maxLength={128}
                  value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
              </div>
              <div><button className="btn btn-primary" disabled={busy === "password"}>{me.has_password ? "Change password" : "Set password"}</button></div>
              {!me.has_password && <p className="cc-muted acct-note">You sign in with Google. A password lets you sign in with your email too.</p>}
            </form>
          </section>

          <section className="cc-panel" aria-labelledby="signin-h">
            <h2 id="signin-h">Sign-in methods</h2>
            <p className="acct-note" style={{ margin: 0 }}>Email and password: <b>{me.has_password ? "on" : "not set"}</b></p>
            <p className="acct-note" style={{ margin: "6px 0 0" }}>Google: <b>{me.google_linked ? "linked" : "not linked"}</b>
              {!me.google_linked && <span className="cc-muted">. Sign in once with Google using {me.email} to link it.</span>}</p>
            <p className="acct-note">Lost a device or used a shared computer? End every session, including this one.</p>
            <button type="button" className="btn btn-secondary btn-sm" onClick={signOutEverywhere} disabled={busy === "everywhere"}>Sign out everywhere</button>
          </section>

          <section className="cc-panel" aria-labelledby="email-h">
            <h2 id="email-h">Emails</h2>
            <WeeklyEmailToggle role={me.role} onNotice={setNotice} />
          </section>

          <section className="cc-panel acct-danger" aria-labelledby="del-h">
            <h2 id="del-h">Delete account</h2>
            <p className="acct-note" style={{ marginTop: 0 }}>
              {me.role === "recruiter"
                ? "This removes your account, your job postings and the CVs uploaded to them."
                : "This removes your account, your CVs, your tracker and your learning progress."} It can't be undone.
            </p>
            <form onSubmit={deleteAccount}>
              <label htmlFor="acct-del" className="form-label">Type your email to confirm</label>
              <div className="acct-row">
                <input id="acct-del" className="form-input" autoComplete="off" value={confirmEmail} onChange={(e) => setConfirmEmail(e.target.value)} />
                {!me.has_password && <button className="btn acct-del-btn" disabled={busy === "delete" || confirmEmail.trim().toLowerCase() !== me.email}>Delete account</button>}
              </div>
              {me.has_password && (
                <>
                  <label htmlFor="acct-del-pw" className="form-label" style={{ marginTop: 12 }}>Your password</label>
                  <div className="acct-row">
                    <input id="acct-del-pw" type="password" autoComplete="current-password" className="form-input" value={deletePw} onChange={(e) => setDeletePw(e.target.value)} />
                    <button className="btn acct-del-btn" disabled={busy === "delete" || confirmEmail.trim().toLowerCase() !== me.email || !deletePw}>Delete account</button>
                  </div>
                </>
              )}
            </form>
          </section>
        </div>
      )}

      <p className="cc-muted" style={{ fontSize: 14 }}><a href="/terms">Terms</a> · <a href="/privacy">Privacy</a> · <a href="/privacy#grievance">Grievance Officer</a></p>
      <Notice notice={notice} onClose={(n) => setNotice((now) => (now === n ? null : now))} />
      <style>{`
        .acct { columns: 2 380px; column-gap: 20px; }
        .acct > section { break-inside: avoid; margin-bottom: 20px; }
        .acct-row { display: flex; gap: 10px; align-items: stretch; }
        .acct-row .form-input { flex: 1; min-width: 0; }
        .acct-stack { display: grid; gap: 14px; }
        .acct-note { font-size: 14px; margin: 10px 0 0; }
        .acct-danger { border-color: rgba(179, 38, 30, 0.35); }
        .acct-del-btn { background: var(--cc-red); color: var(--cc-panel); border: none; white-space: nowrap; }
        .acct-del-btn:disabled { opacity: 0.45; cursor: not-allowed; }
        @media (max-width: 520px) { .acct-row { flex-direction: column; } }
      `}</style>
    </DashShell>
  );
}
