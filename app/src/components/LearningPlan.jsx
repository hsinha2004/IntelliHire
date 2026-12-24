import React, { useEffect, useState } from "react";
import { BookOpen, CheckCircle2, ExternalLink, Hammer } from "lucide-react";
import { learningAPI, errorMessage as detail } from "../services/api";
import { skillName } from "../lib/skills";

// The AI names resources but never writes URLs (it invents them), so each name opens a web search.
const searchUrl = (title) => `https://duckduckgo.com/?q=${encodeURIComponent(title)}`;

function SkillCard({ item, source, onChange, onLearned, onNotice }) {
  const name = skillName(item.skill);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  const togglePlan = async () => {
    if (open || item.plan) return setOpen(!open);
    setLoading(true);
    try {
      const res = await learningAPI.plan(item.skill);
      onChange({ skill: item.skill, plan: res.data });
      setOpen(true);
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't make a plan right now. Try again in a moment.") });
    } finally {
      setLoading(false);
    }
  };

  const toggleLearned = async () => {
    setSaving(true);
    try {
      const res = await learningAPI.setLearned(item.skill, !item.learned);
      onChange({ skill: item.skill, learned: res.data.learned });
      onLearned();
      onNotice({
        type: "success",
        text: res.data.learned
          ? `Counted ${name} in your match scores (${res.data.rescored} job${res.data.rescored === 1 ? "" : "s"} updated). Add it to your resume too: the recruiter's score counts only what is on it.`
          : `${name} is no longer counted in your scores.`,
      });
    } catch (err) {
      onNotice({ type: "error", text: detail(err, "Couldn't save that. Try again.") });
    } finally {
      setSaving(false);
    }
  };

  const plan = item.plan;
  return (
    <article className={`lrn-skill${item.learned ? " learned" : ""}`}>
      <div className="lrn-skill-head">
        <div>
          <h3>{name}</h3>
          <p className="lrn-muted">
            {item.jobs > 0 ? `Wanted by ${item.jobs} of your tracked jobs`
              : item.learned ? "Marked as learned"
              : source !== "resume" ? "No longer missing"
              : item.domain ? `Common in ${item.domain} roles like the ones your resume points to` : "Often listed next to the skills on your resume"}
          </p>
        </div>
        <div className="lrn-actions">
          <button type="button" className="btn btn-secondary btn-sm" onClick={togglePlan} disabled={loading} aria-expanded={open}>
            <BookOpen size={14} /> {loading ? "Making plan…" : open ? "Hide plan" : "Study plan"}
          </button>
          <button type="button" className={`btn btn-sm ${item.learned ? "btn-success" : "btn-ghost"}`} onClick={toggleLearned}
            disabled={saving} aria-pressed={item.learned}>
            <CheckCircle2 size={14} /> {item.learned ? "Learned" : "Mark as learned"}
          </button>
        </div>
      </div>
      {open && plan && (
        <div className="lrn-plan">
          <p>{plan.why}</p>
          <h4>Steps</h4>
          <ol>{plan.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
          <h4>Free resources</h4>
          <ul className="lrn-resources">
            {plan.resources.map((r, i) => (
              <li key={i}>
                <a href={searchUrl(r.title)} target="_blank" rel="noreferrer">{r.title} <ExternalLink size={12} /></a>
                <span className="lrn-kind">{r.kind}</span>
              </li>
            ))}
          </ul>
          <h4><Hammer size={14} /> Weekend project: {plan.project.title}</h4>
          <p>{plan.project.description}</p>
        </div>
      )}
    </article>
  );
}

/** onLearned runs after a skill is marked or unmarked, because every match score follows it. */
export default function LearningPlan({ onLearned, onNotice }) {
  const [data, setData] = useState(null);
  const load = () => learningAPI.get().then((res) => setData(res.data), () => setData("error"));
  useEffect(() => { load(); }, []);

  if (!data) return <div className="spinner" style={{ margin: "3rem auto" }} />;
  if (data === "error") return (
    <div className="cc-panel cc-empty" role="alert">
      <h2>Couldn't load your learning plan</h2>
      <button type="button" className="btn btn-primary" onClick={() => { setData(null); load(); }}>Try again</button>
    </div>
  );
  // only what changed: a slow study plan must not undo a "Learned" pressed meanwhile
  const replace = (change) => setData((d) => ({ ...d, skills: d.skills.map((s) => (s.skill === change.skill ? { ...s, ...change } : s)) }));

  return (
    <div className="lrn">
      <div className="cc-title">
        <div>
          <h2>Learn</h2>
          <p>
            {data.source === "tracker"
              ? "The skills your tracked jobs ask for that your resume doesn't show, most wanted first."
              : "Skills that roles like yours often ask for. Save a few jobs to your tracker and this list switches to what those jobs want."}
            {" "}Mark a skill as learned to count it in your match scores.
          </p>
        </div>
      </div>
      {data.skills.length === 0
        ? <p className="lrn-muted">{data.source === "tracker" ? "Your resume already shows every skill your tracked jobs ask for."
            : "Nothing to suggest yet. Save some jobs to your tracker, and this lists the skills they ask for."}</p>
        : data.skills.map((item) => <SkillCard key={item.skill} item={item} source={data.source} onChange={replace} onLearned={onLearned} onNotice={onNotice} />)}

      <style>{`
        .lrn-muted { color: var(--text-muted); font-size: 0.875rem; margin: 0; }
        .lrn-skill { background: var(--bg-card); border: 1px solid var(--border-primary); border-radius: var(--radius-xl); padding: 1rem 1.25rem; margin-bottom: 0.75rem; }
        .lrn-skill.learned { border-color: rgba(22, 163, 74, 0.35); }
        .lrn-skill-head { display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap; }
        .lrn-skill h3 { font-size: 1rem; font-weight: 600; margin: 0 0 0.125rem; }
        .lrn-actions { display: flex; gap: 0.5rem; flex-wrap: wrap; }
        .lrn-plan { border-top: 1px solid var(--border-primary); margin-top: 1rem; padding-top: 1rem; font-size: 0.875rem; line-height: 1.6; }
        .lrn-plan p { margin: 0 0 0.5rem; }
        .lrn-plan h4 { font-size: 0.875rem; font-weight: 600; margin: 1rem 0 0.375rem; display: flex; align-items: center; gap: 0.375rem; }
        .lrn-plan ol { padding-left: 1.25rem; margin: 0; }
        .lrn-resources { list-style: none; padding: 0; margin: 0; }
        .lrn-resources li { display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.25rem; }
        .lrn-resources a { color: var(--primary-ink); font-weight: 500; display: inline-flex; align-items: center; gap: 0.25rem; }
        .lrn-kind { font-size: 0.75rem; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.04em; }
      `}</style>
    </div>
  );
}
