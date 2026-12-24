import React, { useEffect, useRef, useState } from "react";
import { Plus, RefreshCw, X, ExternalLink, Sparkles, Copy, Trash2, Save, MessageSquare, CalendarPlus } from "lucide-react";
import { applicationsAPI, resumeAPI, errorMessage as detail } from "../services/api";
import { Flap, scoreTone } from "./Concourse";
import Messages from "./Messages";
import { skillName } from "../lib/skills";
import { download } from "../lib/download";
import { asUtc } from "../lib/dates";
import { keepTabInside } from "../lib/dialog";

export const confirmWithdraw = (decision, closed) => window.confirm(closed
  ? "Withdraw this application? The job takes no new applications, so you can't apply again."
  : decision === "pending"
  ? "Withdraw this application? The recruiter will no longer see it."
  : "Withdraw this application? The recruiter's decision stays on record if you apply again.");

const STATUS_TONE = { interview: "amber", offer: "green", rejected: "red" };
// For jobs applied to on IntelliHire: what the recruiter has decided, read live from the portal.
const DECISION_LABEL = {
  pending: "Waiting on the recruiter", shortlisted: "Shortlisted by the recruiter", accepted: "Accepted by the recruiter",
  rejected: "Rejected by the recruiter", withdrawn: "You withdrew", closed: "The recruiter closed this job",
};
// for a job that is gone: that, after the recruiter's decision if there was one
export const closedText = (app) => (["shortlisted", "accepted", "rejected"].includes(app.last_decision)
  ? `${DECISION_LABEL[app.last_decision]}. The job has closed since` : DECISION_LABEL.closed);

const STATUSES = [
  { id: "saved", label: "Saved" },
  { id: "applied", label: "Applied" },
  { id: "interview", label: "Interview" },
  { id: "offer", label: "Offer" },
  { id: "rejected", label: "Rejected" },
];
export const EMPTY_FORM = { title: "", company: "", url: "", location: "", description: "" };
const fmtDate = (d) => asUtc(d).toLocaleDateString(undefined, { day: "numeric", month: "short" });
const fmtWhen = (d) => asUtc(d).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
// datetime-local inputs take local time without a zone
const toLocalInput = (d) => (d ? new Date(asUtc(d) - asUtc(d).getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "");

const FOLLOW_UP_DAYS = 7; // as the weekly email's reminder
const daysAtStage = (app) => {
  const at = app.status_history?.[app.status_history.length - 1]?.at || app.updated_at;
  return at ? Math.floor((Date.now() - asUtc(at)) / 86400000) : 0;
};
// Jobs posted here are left out: their recruiter can't be written to, and decides the stage.
const waitingDays = (app) => (app.status === "applied" && !app.job_id && daysAtStage(app) >= FOLLOW_UP_DAYS ? daysAtStage(app) : 0);
const followUpText = (app, days) => `Hi,

I applied for the ${app.title} role at ${app.company} ${days} days ago and wanted to check whether there is any update on my application. I'm still very interested, and happy to share anything else you need.

Thank you,`;

/** One-hour calendar invite (RFC 5545) for the interview, which any calendar app can import. */
function interviewIcs(app) {
  const text = (s) => s.replace(/[\\;,]/g, (c) => `\\${c}`).replace(/\r?\n/g, "\\n");
  const stamp = (d) => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  const start = asUtc(app.interview_at);
  return ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//IntelliHire//Tracker//EN", "BEGIN:VEVENT",
    `UID:${app.id}-interview@intellihire`, `DTSTAMP:${stamp(new Date())}`,
    `DTSTART:${stamp(start)}`, `DTEND:${stamp(new Date(start.getTime() + 3600000))}`,
    `SUMMARY:${text(`Interview: ${app.title} at ${app.company}`)}`,
    `DESCRIPTION:${text(app.url ? `Job posting: ${app.url}` : "From your IntelliHire tracker")}`,
    "END:VEVENT", "END:VCALENDAR"].map((l) => l.match(/.{1,74}/gu).join("\r\n ")).join("\r\n");
}

/** Match score over time as a small line chart. */
function ScoreHistory({ history }) {
  if (!history?.length) return <p className="trk-muted">No score yet. Add a description and upload a resume to get one.</p>;
  const w = 260, h = 64, pad = 6;
  const pts = history.map((p, i) => [
    history.length === 1 ? w / 2 : pad + (i * (w - 2 * pad)) / (history.length - 1),
    h - pad - (p.score / 100) * (h - 2 * pad),
  ]);
  const first = history[0].score, last = history[history.length - 1].score;
  return (
    <div>
      <svg width={w} height={h} role="img" aria-label={`Match score went from ${Math.round(first)}% to ${Math.round(last)}% over ${history.length} checks`}>
        <line x1={pad} x2={w - pad} y1={h / 2} y2={h / 2} stroke="var(--border-primary)" strokeDasharray="3 3" />
        <polyline points={pts.map((p) => p.join(",")).join(" ")} fill="none" stroke="var(--primary)" strokeWidth="2" strokeLinejoin="round" />
        {pts.map(([x, y], i) => <circle key={i} cx={x} cy={y} r="3" fill="var(--primary)" />)}
      </svg>
      <p className="trk-muted">
        {history.length} check{history.length > 1 ? "s" : ""} since {fmtDate(history[0].at)} · now {Math.round(last)}%
        {history.length > 1 && last !== first && ` (${last > first ? "+" : ""}${Math.round(last - first)})`}
      </p>
    </div>
  );
}

function CopyButton({ text, label, onNotice }) {
  return (
    <button type="button" className="btn btn-ghost btn-sm" onClick={() =>
      navigator.clipboard.writeText(text).then(
        () => onNotice({ type: "success", text: `${label} copied` }),
        () => onNotice({ type: "error", text: "Couldn't copy. Select the text and copy it by hand." }),
      )}>
      <Copy size={14} /> Copy
    </button>
  );
}

const hasText = (answers) => Object.values(answers).some((t) => t.trim());

/** Text practice interview: AI questions from the job and the candidate's gaps, feedback per answer. */
function InterviewSection({ app, setApp, dirty, drafts, setDrafts, onNotice }) {
  const [starting, setStarting] = useState(false);
  const [busyIndex, setBusyIndex] = useState(null);
  const questions = app.interview?.questions || [];

  const start = async () => {
    if ((questions.some((q) => q.feedback) || hasText(drafts))
      && !window.confirm("Get new questions? Your answers to these ones and their feedback are deleted.")) return;
    setStarting(true);
    try {
      const res = await applicationsAPI.startInterview(app.id);
      setApp((a) => ({ ...a, interview: res.data }));
      setDrafts({});
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't start the interview. Try again in a moment.") });
    } finally {
      setStarting(false);
    }
  };

  const answer = async (i) => {
    setBusyIndex(i);
    try {
      const res = await applicationsAPI.answerInterview(app.id, i, drafts[i]);
      setApp((a) => {
        const qs = [...a.interview.questions];
        qs[i] = { ...qs[i], ...res.data };
        return { ...a, interview: { ...a.interview, questions: qs } };
      });
      setDrafts((d) => ({ ...d, [i]: "" })); // saved with its feedback now
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't get feedback. Try again in a moment.") });
    } finally {
      setBusyIndex(null);
    }
  };

  const answered = questions.filter((q) => q.feedback);
  const avg = answered.length ? (answered.reduce((s, q) => s + q.feedback.score, 0) / answered.length).toFixed(1) : null;

  return (
    <section>
      <div className="trk-row" style={{ justifyContent: "space-between" }}>
        <h3>Practice interview{avg && <span className="trk-muted" style={{ fontWeight: 500 }}> · average {avg}/10</span>}</h3>
        <button type="button" className="btn btn-secondary btn-sm" onClick={start} disabled={starting || busyIndex !== null || dirty}
          title={dirty ? "Save your changes first" : undefined}>
          <MessageSquare size={14} /> {starting ? "Writing questions…" : questions.length ? "New set of questions" : "Start practice"}
        </button>
      </div>
      {!questions.length && <p className="trk-muted">Five questions built from this job and your skill gaps. Answer in writing and get feedback on each answer.</p>}
      <ol className="trk-questions">
        {questions.map((q, i) => (
          <li key={i}>
            <p className="trk-q">{q.question} <span className="skill-tag" style={{ fontSize: "0.6875rem", padding: "0.125rem 0.5rem" }}>{q.focus}</span></p>
            {q.feedback ? (
              <div className="trk-feedback">
                <p className="trk-muted">Your answer: {q.answer}</p>
                <p><strong>{q.feedback.score}/10</strong></p>
                {q.feedback.strengths.length > 0 && <p><strong>Good:</strong> {q.feedback.strengths.join(" ")}</p>}
                {q.feedback.improvements.length > 0 && <p><strong>Improve:</strong> {q.feedback.improvements.join(" ")}</p>}
                <details><summary>Stronger answer</summary><p>{q.feedback.sample_answer}</p></details>
              </div>
            ) : (
              <>
                <label className="sr-only" htmlFor={`trk-ans-${i}`}>Your answer to question {i + 1}</label>
                <textarea id={`trk-ans-${i}`} className="form-textarea" style={{ minHeight: 90 }} maxLength={4000}
                  placeholder="Type your answer as you would say it…"
                  value={drafts[i] || ""} onChange={(e) => setDrafts({ ...drafts, [i]: e.target.value })} />
                <button type="button" className="btn btn-primary btn-sm" style={{ marginTop: "0.5rem" }}
                  disabled={!drafts[i]?.trim() || busyIndex !== null || starting} onClick={() => answer(i)}>
                  {busyIndex === i ? "Reviewing…" : "Get feedback"}
                </button>
              </>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

function DetailModal({ row, onClose, onChanged, onDeleted, onWithdrawn, onNotice }) {
  const { id } = row; // the row also has the message counts and job_closed, which the single job does not
  const [app, setApp] = useState(null);
  const [draft, setDraft] = useState({ notes: "", description: "", interview: "" });
  const [answers, setAnswers] = useState({}); // practice answers typed but not sent for feedback yet
  const [reply, setReply] = useState("");
  const modalRef = useRef(null);
  const [saving, setSaving] = useState(false);
  const [tailoring, setTailoring] = useState(false);

  useEffect(() => {
    applicationsAPI.get(id).then(
      (res) => { setApp(res.data); setDraft({ notes: res.data.notes || "", description: res.data.description || "", interview: toLocalInput(res.data.interview_at) }); },
      (err) => { onNotice({ type: "error", text: detail(err, "Couldn't open this job.") }); onClose(); },
    );
    const opener = document.activeElement;
    modalRef.current?.focus();
    const onKey = (e) => (e.key === "Escape" ? closeRef.current() : keepTabInside(e, modalRef.current));
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); opener?.focus?.(); };
  }, [id]);

  const save = async (changes) => {
    setSaving(true);
    try {
      const res = await applicationsAPI.update(id, changes);
      setApp((a) => ({ ...res.data, tailored: a.tailored, interview: a.interview }));  // the PATCH reply leaves both out
      onChanged(res.data);
      onNotice({ type: "success", text: "Saved" });
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't save. Try again.") });
    } finally {
      setSaving(false);
    }
  };

  const tailor = async () => {
    setTailoring(true);
    try {
      await applicationsAPI.tailor(id);
      const res = await applicationsAPI.get(id);  // the server decides how many versions are kept
      setApp((a) => ({ ...a, tailored: res.data.tailored }));
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Tailoring failed. Try again in a moment.") });
    } finally {
      setTailoring(false);
    }
  };

  const remove = async () => {
    if (!window.confirm(`Remove ${app.title} from your tracker? Its notes, tailored resumes and practice answers are deleted.${
      sentHere ? " Your application stays with the recruiter; to pull it back, withdraw it first." : ""}`)) return;
    try {
      await applicationsAPI.delete(id);
      onDeleted(id);
      onClose();
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't remove this job.") });
    }
  };

  const withdraw = async () => {
    if (!confirmWithdraw(app.decision, row.job_closed)) return;
    try {
      await resumeAPI.withdrawFromJob(app.match.resume_id, app.job_id);
      const left = { id, status: "saved", decision: "withdrawn" };
      setApp((a) => ({ ...a, ...left }));
      onChanged(left);
      onWithdrawn(app.job_id);
      onNotice({ type: "success", text: "Application withdrawn." });
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't withdraw your application. Try again in a moment.") });
    }
  };

  const versions = [...(app?.tailored || [])].reverse();
  const dirty = app && (draft.notes !== (app.notes || "") || draft.description !== (app.description || "")
    || draft.interview !== toLocalInput(app.interview_at));
  const waiting = app ? waitingDays(app) : 0;
  const sentHere = Boolean(app?.job_id) && !["withdrawn", "closed"].includes(app.decision);
  const close = () => {
    if ((dirty || reply.trim() || hasText(answers)) && !window.confirm("Close without saving? What you typed here will be lost.")) return;
    onClose();
  };
  const closeRef = useRef(close); // the key handler is set once, so it reads the current one here
  closeRef.current = close;

  return (
    <div className="trk-overlay" onClick={(e) => e.target === e.currentTarget && close()}>
      <div className="trk-modal" role="dialog" aria-modal="true" aria-labelledby="trk-modal-title" tabIndex={-1} ref={modalRef}>
        {!app ? <div className="spinner" style={{ margin: "3rem auto" }} /> : (
          <>
            <div className="trk-modal-head">
              <div>
                <h2 id="trk-modal-title">{app.title}</h2>
                <p className="trk-muted">{app.company}{app.location ? ` · ${app.location}` : ""}</p>
              </div>
              <button type="button" className="btn btn-ghost btn-sm" onClick={close} aria-label="Close" autoFocus><X size={18} /></button>
            </div>

            <div className="trk-row">
              {app.job_id ? (
                <div className="trk-field">
                  <span className="form-label">Status</span>
                  <p className="trk-fixed">
                    {app.decision === "closed" ? `${closedText(app)}.`
                      : `${STATUSES.find((s) => s.id === app.status)?.label}. ${DECISION_LABEL[app.decision] || "The recruiter sets this."}${row.job_closed ? ". The job takes no new applications." : ""}`}
                  </p>
                </div>
              ) : (
                <label className="trk-field">
                  <span className="form-label">Status</span>
                  <select className="form-select" value={app.status} disabled={saving} onChange={(e) => save({ status: e.target.value })}>
                    {STATUSES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
                  </select>
                </label>
              )}
              {app.url && <a className="btn btn-secondary btn-sm" href={app.url} target="_blank" rel="noreferrer">Job posting <ExternalLink size={14} /></a>}
              {sentHere && app.match && (
                <button type="button" className="btn btn-ghost btn-sm" onClick={withdraw}><X size={14} /> Withdraw application</button>
              )}
              <button type="button" className="btn btn-ghost btn-sm" onClick={remove}><Trash2 size={14} /> Remove</button>
            </div>

            {row.messages > 0 && (
              <section aria-labelledby="trk-msgs-h">
                <h3 id="trk-msgs-h">Messages</h3>
                <Messages side="candidate" other="Recruiter" load={() => applicationsAPI.messages(id)} send={(text) => applicationsAPI.reply(id, text)}
                  draft={reply} setDraft={setReply} onNotice={onNotice}
                  note="The recruiter reads this on IntelliHire. They don't see your email address."
                  closed={app.decision === "withdrawn" && "You withdrew this application, so you can't reply any more."}
                  onRead={() => onChanged({ id, unread: 0 })} onSent={() => onNotice({ type: "success", text: "Reply sent. The recruiter sees it on IntelliHire." })} />
              </section>
            )}

            {waiting > 0 && (
              <section aria-labelledby="trk-follow-h">
                <h3 id="trk-follow-h">No news for {waiting} days</h3>
                <p className="trk-muted">A short, polite follow-up often gets a reply. Here is one to send to the recruiter or hiring manager.</p>
                <p className="trk-draft">{followUpText(app, waiting)}</p>
                <CopyButton text={followUpText(app, waiting)} label="Follow-up" onNotice={onNotice} />
              </section>
            )}

            <section>
              <h3>Match score</h3>
              <ScoreHistory history={app.score_history} />
              {app.match?.missing_skills?.length > 0 && (
                <div className="trk-tags">
                  {app.match.missing_skills.slice(0, 8).map((s) => <span key={s} className="skill-tag missing">{skillName(s)}</span>)}
                </div>
              )}
            </section>

            <section>
              <div className="trk-row" style={{ alignItems: "flex-end", marginBottom: "1rem" }}>
                <label className="trk-field" style={{ margin: 0 }}>
                  <span className="form-label">Interview date and time</span>
                  <input type="datetime-local" className="form-input" min="2000-01-01T00:00" max="2100-12-31T23:59" value={draft.interview}
                    onChange={(e) => setDraft({ ...draft, interview: e.target.value })} />
                </label>
                {app.interview_at && (
                  <button type="button" className="btn btn-secondary btn-sm" disabled={dirty} title={dirty ? "Save your changes first" : undefined}
                    onClick={() => download(interviewIcs(app), "interview.ics", "text/calendar")}>
                    <CalendarPlus size={14} /> Add to calendar
                  </button>
                )}
              </div>
              <p className="trk-muted" style={{ margin: "-0.5rem 0 1rem" }}>With application emails on, you get a reminder the day before.</p>
              <label className="form-label" htmlFor="trk-notes">Notes</label>
              <textarea id="trk-notes" className="form-textarea" style={{ minHeight: 70 }} maxLength={5000}
                placeholder="Recruiter name, interview date, salary range…"
                value={draft.notes} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} />
              <label className="form-label" htmlFor="trk-desc" style={{ marginTop: "1rem" }}>Job description</label>
              <textarea id="trk-desc" className="form-textarea" maxLength={20000}
                readOnly={sentHere} title={sentHere ? "The recruiter's text. It follows their posting." : undefined}
                value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
              <button type="button" className="btn btn-primary btn-sm" style={{ marginTop: "0.75rem" }} disabled={!dirty || saving}
                onClick={() => save({ notes: draft.notes, description: draft.description,
                  interview_at: draft.interview ? new Date(draft.interview).toISOString() : null })}>
                <Save size={14} /> {saving ? "Saving…" : "Save changes"}
              </button>
            </section>

            <section>
              <div className="trk-row" style={{ justifyContent: "space-between" }}>
                <h3>Tailored resume &amp; cover letter</h3>
                <button type="button" className="btn btn-primary btn-sm" onClick={tailor} disabled={tailoring || dirty}
                  title={dirty ? "Save your changes first" : undefined}>
                  <Sparkles size={14} /> {tailoring ? "Writing… (up to 30s)" : versions.length ? "New version" : "Tailor for this job"}
                </button>
              </div>
              {!versions.length && <p className="trk-muted">Rewrites your resume bullets and drafts a cover letter for this job. It only rewords what your resume already says.</p>}
              {versions.map((v, i) => (
                <details key={v.created_at} className="trk-version" open={i === 0}>
                  <summary>Version {versions.length - i} · {fmtDate(v.created_at)}</summary>
                  <h4>Summary <CopyButton text={v.summary} label="Summary" onNotice={onNotice} /></h4>
                  <p>{v.summary}</p>
                  <h4>Bullets <CopyButton text={v.bullets.map((b) => `• ${b.rewritten}`).join("\n")} label="Bullets" onNotice={onNotice} /></h4>
                  <ul className="trk-bullets">
                    {v.bullets.map((b, j) => (
                      <li key={j}>
                        <p className="trk-old">{b.original}</p>
                        <p>{b.rewritten}</p>
                        <p className="trk-muted">{b.reason}</p>
                      </li>
                    ))}
                  </ul>
                  {v.keywords_to_add.length > 0 && (
                    <>
                      <h4>Keywords you can add</h4>
                      <div className="trk-tags">{v.keywords_to_add.map((k) => <span key={k} className="skill-tag">{k}</span>)}</div>
                    </>
                  )}
                  <h4>Cover letter <CopyButton text={v.cover_letter} label="Cover letter" onNotice={onNotice} /></h4>
                  <p style={{ whiteSpace: "pre-line" }}>{v.cover_letter}</p>
                </details>
              ))}
            </section>

            <InterviewSection app={app} setApp={setApp} dirty={dirty} drafts={answers} setDrafts={setAnswers} onNotice={onNotice} />
          </>
        )}
      </div>
    </div>
  );
}

export default function ApplicationTracker({ form, setForm, onNotice, onWithdrawn }) {
  const [apps, setApps] = useState(null);
  const [showForm, setShowForm] = useState(() => hasText(form)); // typed before a look at another tab
  const [busy, setBusy] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [stage, setStage] = useState("all");

  const load = () => applicationsAPI.list().then((res) => setApps(res.data), () => setApps((now) => (Array.isArray(now) ? now : "error")));
  const saves = useRef(Promise.resolve()); // stage changes go one after another, so the last one picked is the one that stays
  useEffect(() => { load(); }, []);

  const replace = (updated) => setApps((list) => list.map((a) => (a.id === updated.id ? { ...a, ...updated } : a)));

  const move = (app, status) => {
    if (app.status === status) return;
    replace({ id: app.id, status });
    saves.current = saves.current.then(async () => {
      try {
        const { data } = await applicationsAPI.update(app.id, { status });
        setApps((list) => list.map((a) => (a.id === app.id && a.status === status ? { ...a, ...data } : a))); // not over a newer pick
      } catch (err) {
        await load();
        onNotice({ type: "error", text: detail(err, "Couldn't move that job. Try again.") });
      }
    });
  };

  const add = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v.trim() || (k === "description" ? "" : null)]));
      const res = await applicationsAPI.create({ ...body, source: "manual" });
      setApps((list) => [res.data, ...list]);
      setForm(EMPTY_FORM);
      setShowForm(false);
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't add that job. Check the fields and try again.") });
    } finally {
      setBusy(false);
    }
  };

  const rescore = async () => {
    setBusy(true);
    try {
      const res = await applicationsAPI.rescore();
      await load();
      onNotice({ type: "success", text: `Updated ${res.data.updated} score${res.data.updated === 1 ? "" : "s"} with your active resume` });
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't update scores.") });
    } finally {
      setBusy(false);
    }
  };

  if (!apps) return <div className="spinner" style={{ margin: "3rem auto" }} />;
  if (apps === "error") return (
    <div className="cc-panel cc-empty" role="alert">
      <h1 style={{ fontSize: "var(--fs-lg)", margin: "0 0 8px" }}>Couldn't load your tracker</h1>
      <p>Your jobs are safe. Check your connection.</p>
      <button type="button" className="btn btn-primary" onClick={() => { setApps(null); load(); }}>Try again</button>
    </div>
  );

  const scored = apps.filter((a) => a.match && a.status !== "rejected");
  const avg = scored.length ? Math.round(scored.reduce((s, a) => s + a.match.score, 0) / scored.length) : null;

  const shown = stage === "all" ? apps : apps.filter((a) => a.status === stage);
  const label = (id) => STATUSES.find((st) => st.id === id)?.label || id;

  return (
    <div className="trk">
      <div className="cc-title">
        <div>
          <h1>Tracker</h1>
          <p>
            {apps.length ? `${apps.length} job${apps.length === 1 ? "" : "s"} tracked` : "Save jobs from the Jobs tab, or add one by hand."}
            {avg !== null && ` · average match ${avg}`}
          </p>
        </div>
        <div className="cc-actions">
          {apps.length > 0 && (
            <button type="button" className="btn btn-secondary" onClick={rescore} disabled={busy}>
              <RefreshCw size={15} aria-hidden="true" /> Rescore with active resume
            </button>
          )}
          <button type="button" className="btn btn-primary" onClick={() => setShowForm((v) => !v)} aria-expanded={showForm}>
            <Plus size={15} aria-hidden="true" /> Add job
          </button>
        </div>
      </div>

      {showForm && (
        <form className="cc-panel trk-form" onSubmit={add}>
          <div className="trk-grid">
            <label className="trk-field"><span className="form-label">Job title *</span>
              <input className="form-input" required maxLength={200} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
            <label className="trk-field"><span className="form-label">Company *</span>
              <input className="form-input" required maxLength={200} value={form.company} onChange={(e) => setForm({ ...form, company: e.target.value })} /></label>
            <label className="trk-field"><span className="form-label">Link</span>
              <input className="form-input" type="url" maxLength={2000} placeholder="https://" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} /></label>
            <label className="trk-field"><span className="form-label">Location</span>
              <input className="form-input" maxLength={200} value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} /></label>
          </div>
          <label className="trk-field"><span className="form-label">Job description (paste it for a match score)</span>
            <textarea className="form-textarea" maxLength={20000} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
          <div className="trk-row" style={{ marginTop: "1rem" }}>
            <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>{busy ? "Adding…" : "Add to tracker"}</button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowForm(false)}>Cancel</button>
          </div>
        </form>
      )}

      {apps.length > 0 && (
        <div className="cc-toolbar">
          <div className="cc-seg" role="group" aria-label="Show stage">
            {[{ id: "all", label: "All" }, ...STATUSES].map((st) => (
              <button key={st.id} type="button" aria-pressed={stage === st.id} onClick={() => setStage(st.id)}>
                {st.label}<em>{st.id === "all" ? apps.length : apps.filter((a) => a.status === st.id).length}</em>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="board-frame">
        <div className="board-scroll">
          <table className="board">
            <caption>Your applications</caption>
            <thead>
              <tr>
                <th scope="col">Match</th><th scope="col">Role</th><th scope="col" className="opt">City</th>
                <th scope="col" className="opt">Updated</th><th scope="col">Status</th><th scope="col" className="acts wide"><span className="sr-only">Move to stage</span></th>
              </tr>
            </thead>
            <tbody>
              {shown.length === 0 && (
                <tr className="empty"><td colSpan={6}>{apps.length ? `Nothing at ${label(stage)} right now.` : "No applications yet. Save a job from the Jobs tab or press Add job."}</td></tr>
              )}
              {shown.map((app) => {
                const stagePicker = (
                  <select className="bsel" value={app.status} aria-label={`Stage of ${app.title}`} onChange={(e) => move(app, e.target.value)}>
                    {STATUSES.map((st) => <option key={st.id} value={st.id}>{st.label}</option>)}
                  </select>
                );
                // a closed job has no stage left to show or move, so the row says only that
                const closed = app.decision === "closed";
                return (
                <tr key={app.id}>
                  <td className={`num ${scoreTone(app.match?.score)}`}>{app.match ? <Flap value={Math.round(app.match.score)} /> : "—"}</td>
                  <td className="wrap">
                    <button type="button" className="rowlink" onClick={() => setOpenId(app.id)}>
                      <span className="main">{app.title}</span><span className="sub">{app.company}</span>
                      {app.unread > 0 && <span className="sub amber">{app.unread} new message{app.unread === 1 ? "" : "s"} from the recruiter</span>}
                    </button>
                  </td>
                  <td className="opt wrap dim" style={{ maxWidth: 200 }}>{app.location || "—"}</td>
                  <td className="opt dim">{app.updated_at ? fmtDate(app.updated_at) : ""}</td>
                  {closed ? <td className="closed">{closedText(app)}</td> : <td className={STATUS_TONE[app.status] || ""}>
                    {app.status === "interview" && <span className="lamp" aria-hidden="true" />}
                    <Flap value={label(app.status)} cells />
                    {app.decision && <span className="sub">{DECISION_LABEL[app.decision]}{app.job_closed && ". No new applications"}</span>}
                    {app.interview_at && asUtc(app.interview_at) > Date.now() && <span className="sub amber">Interview {fmtWhen(app.interview_at)}</span>}
                    {waitingDays(app) > 0 && <span className="sub amber">No news in {waitingDays(app)} days. Follow up?</span>}
                    {!app.job_id && <div className="phone-acts" style={{ marginTop: 6 }}>{stagePicker}</div>}
                  </td>}
                  <td className="acts wide">
                    {closed || app.decision === "withdrawn" ? null : app.job_id ? <span className="dim trk-state">Set by recruiter</span> : stagePicker}
                  </td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {apps.some((a) => a.id === openId) && (
        <DetailModal
          onWithdrawn={onWithdrawn}
          row={apps.find((a) => a.id === openId)}
          onClose={() => setOpenId(null)}
          onChanged={replace}
          onDeleted={(id) => setApps((list) => list.filter((a) => a.id !== id))}
          onNotice={onNotice}
        />
      )}

      <style>{`
        .trk-muted { color: var(--text-muted); font-size: 0.8125rem; margin: 0; }
        .trk-fixed { margin: 0; padding: 9px 0; font-size: 0.9375rem; color: var(--text-primary); }
        .trk-row { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; }
        .trk-form { margin-bottom: 1.25rem; }
        .trk-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 0 1rem; }
        .trk-field { display: block; margin-bottom: 0.75rem; }
        .trk-overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.35); display: flex; justify-content: center; align-items: flex-start; padding: 5vh 1rem; z-index: 1050; overflow-y: auto; }
        .trk-modal:focus { outline: none; }
        .trk-modal { background: var(--bg-card); border-radius: var(--radius-xl); width: min(720px, 100%); padding: 1.75rem; box-shadow: var(--shadow-lg); }
        .trk-modal-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; margin-bottom: 1rem; }
        .trk-modal-head h2 { font-size: 1.375rem; font-weight: 700; margin: 0 0 0.25rem; }
        .trk-modal section { border-top: 1px solid var(--border-primary); padding-top: 1.25rem; margin-top: 1.25rem; }
        .trk-modal h3 { font-size: 1rem; font-weight: 600; margin: 0 0 0.75rem; }
        .trk-modal h4 { font-size: 0.875rem; font-weight: 600; margin: 1rem 0 0.25rem; display: flex; align-items: center; justify-content: space-between; }
        .trk-tags { display: flex; flex-wrap: wrap; gap: 0.375rem; margin-top: 0.75rem; }
        .trk-version { border: 1px solid var(--border-primary); border-radius: var(--radius-md); padding: 0.75rem 1rem; margin-top: 0.75rem; font-size: 0.875rem; line-height: 1.6; }
        .trk-version summary { cursor: pointer; font-weight: 600; }
        .trk-bullets { padding-left: 1.1rem; margin: 0; }
        .trk-bullets li { margin-bottom: 0.75rem; }
        .trk-bullets p { margin: 0; }
        .trk-old { color: var(--text-muted); text-decoration: line-through; }
        .trk-draft { white-space: pre-line; background: var(--bg-secondary); border-radius: var(--radius-md); padding: 0.75rem 1rem; font-size: 0.875rem; line-height: 1.6; margin: 0.75rem 0 0.5rem; }
        .trk-questions { padding-left: 1.25rem; margin: 0.75rem 0 0; font-size: 0.875rem; line-height: 1.6; }
        .trk-questions > li { margin-bottom: 1.25rem; }
        .trk-q { font-weight: 600; margin: 0 0 0.5rem; }
        .trk-feedback { background: var(--bg-secondary); border-radius: var(--radius-md); padding: 0.75rem 1rem; }
        .trk-feedback p { margin: 0 0 0.375rem; }
      `}</style>
    </div>
  );
}
