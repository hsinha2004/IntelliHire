import React, { useState } from "react";
import { CheckCircle2, AlertTriangle, Sparkles, Loader2, ArrowDown, Check, Copy } from "lucide-react";
import { motion } from "framer-motion";
import { resumeAPI, errorMessage } from "../services/api";
import { scoreTone } from "./Concourse";

const RING = 2 * Math.PI * 60;
const SECTION_VIEWS = [["issues", "Issues"], ["ai_rewrite", "Rewrite"], ["bullet_fixes", "Bullet fixes"]];

/** `result` is kept by the dashboard, so the feedback is still there, or still on its way, after a look at another tab. */
const ResumeFeedback = ({ resumeId, jobs = [], result, onResult }) => {
  const { loading, error, data, jobId: analysedJobId = "", jobName } = result?.resumeId === resumeId ? result : {}; // the job it is for
  const [selectedJobId, setSelectedJobId] = useState(analysedJobId);
  const [views, setViews] = useState({}); // section index -> which of SECTION_VIEWS is open
  const [copiedSection, setCopiedSection] = useState(null);

  // the same job can be posted twice; one entry each in the menu
  const uniqueJobs = jobs.filter((job, i, all) => i === all.findIndex((t) => t.title === job.title && t.company === job.company));

  const runAnalysis = async () => {
    const job = uniqueJobs.find((j) => j.job_id === selectedJobId);
    const about = { resumeId, jobId: selectedJobId, jobName: job && `${job.title} at ${job.company}`, run: Date.now() };
    // an answer that comes after another resume's review was started is dropped
    const finish = (outcome) => onResult((now) => (now?.run === about.run ? { ...about, ...outcome } : now));
    onResult({ ...about, loading: true });
    setViews({});
    try {
      const response = await resumeAPI.getFeedback(resumeId, { job_id: selectedJobId || null, job_description: job?.description || null });
      finish({ data: response.data });
    } catch (err) {
      finish({ error: errorMessage(err, "Couldn't analyse your resume right now. Try again in a moment.") });
    }
  };

  const handleCopy = (text, index) => {
    navigator.clipboard.writeText(text);
    setCopiedSection(index);
    setTimeout(() => setCopiedSection(null), 2000);
  };

  const forJob = Boolean(analysedJobId);
  const score = data ? (forJob && data.match_score !== null ? data.match_score : data.overall_score) || 0 : 0;
  const scoreLabel = forJob
    ? data?.match_label || (score >= 75 ? "Strong match" : score >= 50 ? "Good match" : "Poor match")
    : score >= 75 ? "Strong" : score >= 50 ? "Average" : "Needs work";

  return (
    <div className="rf">
      <div className="cc-title">
        <div>
          <h2>AI feedback</h2>
          <p>Section-by-section critique of your resume, and a rewrite ready to paste. Pick a job to tailor it.</p>
        </div>
      </div>

      <div className="cc-panel rf-pick">
        <label htmlFor="rf-job" className="rf-label">Feedback for</label>
        <select id="rf-job" className="form-select" value={selectedJobId} onChange={(e) => setSelectedJobId(e.target.value)}>
          <option value="">Your resume in general</option>
          {uniqueJobs.map((job) => <option key={job.job_id} value={job.job_id}>{job.title} at {job.company}</option>)}
        </select>
        <button type="button" className="btn btn-primary" onClick={runAnalysis} disabled={loading}>
          {loading ? <><Loader2 size={16} className="animate-spin" aria-hidden="true" />Analysing…</> : <><Sparkles size={16} aria-hidden="true" />Analyse resume</>}
        </button>
      </div>

      {loading && <p className="cc-note" role="status">Reading your resume with AI. This takes a few seconds.</p>}

      {error && !loading && (
        <div role="alert" className="cc-panel rf-error">
          <AlertTriangle size={16} aria-hidden="true" />
          <p>{error}</p>
        </div>
      )}

      {data && !loading && !error && (
        <motion.div className="rf-results" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.3 }}>
          <section className="cc-panel rf-hero">
            <div className={`rf-ring ${scoreTone(score)}`}>
              <svg width="140" height="140" viewBox="0 0 140 140" aria-hidden="true">
                <circle cx="70" cy="70" r="60" className="track" />
                <motion.circle cx="70" cy="70" r="60" className="arc" strokeDasharray={RING}
                  initial={{ strokeDashoffset: RING }} animate={{ strokeDashoffset: RING - (score / 100) * RING }}
                  transition={{ duration: 1.2, ease: [0.16, 1, 0.3, 1] }} />
              </svg>
              <div className="val"><b>{score}</b><span>/100</span></div>
              <span className="rf-tag">{scoreLabel}</span>
            </div>
            <div className="rf-summary">
              <h2 className="rf-label">{forJob ? `Match score for ${jobName || "the job you picked"}` : "Overall score, for no job in particular"}</h2>
              <p>{data.overall_summary}</p>
              <div className="cc-chips">
                <span className="ltag have"><Sparkles size={13} aria-hidden="true" />Strongest: {data.strongest_section}</span>
                <span className="ltag need"><ArrowDown size={13} aria-hidden="true" />Weakest: {data.weakest_section}</span>
              </div>
              {data.tone_feedback && <p className="rf-quote">{data.tone_feedback}</p>}
            </div>
          </section>

          <section>
            <h2 className="rf-label">Section by section</h2>
            <div className="cc-stack">
              {data.sections?.map((s, i) => {
                const view = views[i] || "issues";
                const issues = s.issues?.length || 0;
                return (
                  <div key={i} className="cc-panel rf-section">
                    <div className="rf-section-h">
                      <h3>{s.section} <span className={`rf-num ${scoreTone(s.score)}`}>{s.score}/100</span></h3>
                      <span className={`ltag ${issues ? "need" : "have"}`}>
                        {issues ? `${issues} issue${issues === 1 ? "" : "s"}` : <><Check size={13} aria-hidden="true" />Clean</>}
                      </span>
                    </div>
                    <div className="cc-seg" role="group" aria-label={`${s.section} feedback`}>
                      {SECTION_VIEWS.map(([key, label]) => (
                        <button key={key} type="button" aria-pressed={view === key} onClick={() => setViews({ ...views, [i]: key })}>
                          {label}{key === "bullet_fixes" && s.bullet_rewrites?.length > 0 && <em>{s.bullet_rewrites.length}</em>}
                        </button>
                      ))}
                    </div>

                    <div className="rf-view">
                      {view === "issues" && (issues === 0
                        ? <p className="rf-ok"><CheckCircle2 size={16} aria-hidden="true" />This section looks good.</p>
                        : <ul className="rf-list">{s.issues.map((issue, idx) => <li key={idx}>{issue}</li>)}</ul>)}

                      {view === "ai_rewrite" && (<>
                        <div className="rf-row">
                          <span className="rf-label">Improved version</span>
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleCopy(s.rewritten, i)}>
                            {copiedSection === i ? <><Check size={14} aria-hidden="true" />Copied</> : <><Copy size={14} aria-hidden="true" />Copy</>}
                          </button>
                        </div>
                        <div className="rf-text">{s.rewritten || "No rewrite for this section."}</div>
                      </>)}

                      {view === "bullet_fixes" && (!s.bullet_rewrites?.length
                        ? <p className="cc-note">No bullet rewrites for this section.</p>
                        : s.bullet_rewrites.map((br, idx) => (
                          <div key={idx} className="rf-bullet">
                            <div className="rf-before"><span className="rf-label">Before</span><p>{br.original}</p></div>
                            <div className="rf-after"><span className="rf-label">After</span><p>{br.rewritten}</p></div>
                            {br.reason && <p className="cc-note">{br.reason}</p>}
                          </div>
                        )))}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {data.top_missing_keywords?.length > 0 && (
            <section className="cc-panel">
              <h3>{forJob ? "Keywords this job uses that your resume doesn't" : "Keywords your resume could add"}</h3>
              <p className="cc-sub">Add the ones you really have to your Skills or Experience sections.</p>
              <div className="cc-chips">{data.top_missing_keywords.map((kw, i) => <span key={i} className="ltag need">{kw}</span>)}</div>
            </section>
          )}

          {data.ats_tips?.length > 0 && (
            <section className="cc-panel">
              <h3>Tips for resume scanners</h3>
              <p className="cc-sub">Many companies filter resumes with software before a person reads them.</p>
              <ol className="rf-list">{data.ats_tips.map((tip, i) => <li key={i}>{tip}</li>)}</ol>
            </section>
          )}
        </motion.div>
      )}
    </div>
  );
};

export default ResumeFeedback;
