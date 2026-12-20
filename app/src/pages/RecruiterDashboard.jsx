import React, { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Plus, X, Edit, Trash2, Award, Upload, FileText, ThumbsUp, Mail } from "lucide-react";
import { Notice } from "../components/Notice";
import { DashShell, Flap, scoreTone } from "../components/Concourse";
import { jobsAPI, resumeAPI, errorMessage } from "../services/api";
import { skillName } from "../lib/skills";

const RecruiterDashboard = () => {
  const [user, setUser] = useState(null);
  const [notice, setNotice] = useState(null);
  const [jobList, setJobs] = useState(null); // null while loading, so the board never says "no postings" too early
  const jobs = jobList || [];
  const [loadFailed, setLoadFailed] = useState(false);
  const [candidates, setCandidates] = useState([]);
  const [selectedJob, setSelectedJob] = useState(null);
  const [activeTab, setActiveTab] = useState("jobs");
  const [showCreateJob, setShowCreateJob] = useState(false);
  const [showEditJob, setShowEditJob] = useState(false);
  const [editingJobId, setEditingJobId] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [editJobForm, setEditJobForm] = useState({
    title: "",
    company: "",
    description: "",
    location: "",
    job_type: "full-time",
    experience_required: "",
  });
  const [isLoading, setIsLoading] = useState(false);
  // return focus to whatever opened a job dialog once it closes
  const modalOpener = useRef(null);
  const modalOpen = showCreateJob || showEditJob;
  // read during render: the dialog's autoFocus moves focus before any effect runs
  if (modalOpen && !modalOpener.current) modalOpener.current = document.activeElement;
  useEffect(() => {
    if (!modalOpen && modalOpener.current) { modalOpener.current.focus?.(); modalOpener.current = null; }
  }, [modalOpen]);
  const [openRow, setOpenRow] = useState(null);
  const [cvConsent, setCvConsent] = useState(false);
  const [draft, setDraft] = useState(null); // { id, text, sending } for the message being written
  const navigate = useNavigate();

  const [jobForm, setJobForm] = useState({
    title: "",
    company: "",
    description: "",
    location: "",
    job_type: "full-time",
    experience_required: "",
  });

  useEffect(() => {
    const userData = localStorage.getItem("user");
    if (!userData) {
      navigate("/login");
      return;
    }
    const parsedUser = JSON.parse(userData);
    setUser(parsedUser);
    fetchJobs();
  }, [navigate]);

  const fetchJobs = async () => {
    try {
      const response = await jobsAPI.getAll();
      setJobs(response.data);
      setLoadFailed(false);
      return response.data;
    } catch (error) {
      setLoadFailed(true);
      setNotice({ type: "error", text: errorMessage(error, "Couldn't load your jobs. Refresh to try again.") });
    }
  };

  const fetchCandidates = async (jobId) => {
    setIsLoading(true);
    try {
      const response = await jobsAPI.getCandidates(jobId);
      setCandidates(response.data.candidates);
      setSelectedJob(jobs.find((j) => j.job_id === jobId));
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't load candidates for this job. Try again.") });
    } finally {
      setIsLoading(false);
    }
  };

  const openJob = (job) => {
    setSelectedJob(job);
    fetchCandidates(job.job_id);
    setActiveTab("candidates");
  };

  const handleStatusUpdate = async (resumeId, status, undoing = false) => {
    const c = candidates.find((x) => x.resume_id === resumeId);
    const previous = c?.status || "pending";
    try {
      const res = await jobsAPI.updateCandidateStatus(selectedJob.job_id, resumeId, status);
      setCandidates((list) => list.map((x) => x.resume_id === resumeId ? { ...x, status } : x));
      const who = c?.name || "The candidate";
      const delay = res.data.email_delay;
      if (undoing) setNotice({ type: "success", text: `Undone. ${who} is back to ${STATUS_LABEL[status].toLowerCase()}.` });
      else if (delay && c?.user_id !== "recruiter_upload" && STATUS_EMAIL.includes(status)) {
        // The server waits `delay` seconds before emailing; Undo goes a little sooner so it always lands in time.
        setNotice({ type: "success", text: `${who}: ${STATUS_LABEL[status].toLowerCase()}. They'll be emailed in ${delay} seconds.`,
                    ms: (delay - 5) * 1000, action: { label: "Undo", onClick: () => handleStatusUpdate(resumeId, previous, true) } });
      }
    } catch (error) {
      if (error.response?.status === 404) setCandidates(candidates.filter((c) => c.resume_id !== resumeId)); // withdrew since the list loaded
      setNotice({ type: "error", text: errorMessage(error, "Couldn't update the candidate's status. Try again in a moment.") });
    }
  };
  

  const sendMessage = async (e, c) => {
    e.preventDefault();
    setDraft({ ...draft, sending: true });
    try {
      await jobsAPI.messageCandidate(selectedJob.job_id, c.resume_id, draft.text);
      setDraft(null);
      setNotice({ type: "success", text: `Message sent to ${c.name || "the candidate"}.` });
    } catch (error) {
      setDraft((d) => d && { ...d, sending: false });
      setNotice({ type: "error", text: errorMessage(error, "Couldn't send the message. Try again in a moment.") });
    }
  };

  const handleCreateJob = async (e) => {
    e.preventDefault();
    setIsLoading(true);
    try {
      await jobsAPI.create(jobForm);
      setShowCreateJob(false);
      setJobForm({
        title: "",
        company: "",
        description: "",
        location: "",
        job_type: "full-time",
        experience_required: "",
      });
      fetchJobs();
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't post this job. Check the fields; the description can be up to 20,000 characters.") });
    } finally {
      setIsLoading(false);
    }
  };

  const handleEditJobClick = (e, job) => {
    e.stopPropagation();
    setEditingJobId(job.job_id);
    setEditJobForm({
      title: job.title || "",
      company: job.company || "",
      description: job.description || "",
      location: job.location || "",
      job_type: job.job_type || "full-time",
      experience_required: job.experience_required || "",
    });
    setShowEditJob(true);
  };

  const submitEditJob = async (e) => {
    e.preventDefault();
    setIsLoading(true);
    try {
      await jobsAPI.update(editingJobId, editJobForm);
      setShowEditJob(false);
      setEditingJobId(null);
      const list = await fetchJobs();
      if (list && selectedJob?.job_id === editingJobId) setSelectedJob(list.find((j) => j.job_id === editingJobId));
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't save your changes. Check the fields; the description can be up to 20,000 characters.") });
    } finally {
      setIsLoading(false);
    }
  };

  const handleDeleteJob = async (e, jobId) => {
    e.stopPropagation();
    if (window.confirm("Are you sure you want to permanently delete this job?")) {
      setIsLoading(true);
      try {
        await jobsAPI.delete(jobId);
        if (selectedJob?.job_id === jobId) {
          setSelectedJob(null);
          setCandidates([]);
        }
        fetchJobs();
      } catch (error) {
        setNotice({ type: "error", text: errorMessage(error, "Couldn't delete this job. Try again.") });
      } finally {
        setIsLoading(false);
      }
    }
  };

  const viewCv = async (resumeId) => {
    const tab = window.open("", "_blank");
    try {
      const response = await resumeAPI.getPdf(resumeId);
      tab.location.href = URL.createObjectURL(response.data);
    } catch (error) {
      tab.close();
      let detail; // a blob request returns the server's reason as a blob, not JSON
      try { detail = JSON.parse(await error.response.data.text()).detail; } catch { /* network error */ }
      setNotice({ type: "error", text: detail || "Couldn't open this CV. Try again." });
    }
  };

  const handleBatchUpload = async (e) => {
    const files = e.target.files;
    if (!files || files.length === 0) return;
    
    setIsLoading(true);
    // One file per request: a batch of scanned CVs takes minutes, and one long request times out at the proxy
    // while the server still saves them, so a retry would add every CV twice.
    let saved = 0;
    let firstError = null;
    for (const file of Array.from(files)) {
      try {
        const { data } = await jobsAPI.uploadCandidates(selectedJob.job_id, [file]);
        saved += data.inserted_ids.length; // 0 when the file was not a PDF
      } catch (error) {
        firstError = firstError || errorMessage(error, `Couldn't upload ${file.name}.`);
      }
    }
    await fetchCandidates(selectedJob.job_id);
    const skipped = files.length - saved;
    setNotice(saved === files.length
      ? { type: "success", text: `Uploaded and analysed ${saved} resume${saved === 1 ? "" : "s"}.` }
      : { type: saved ? "success" : "error", text: `Uploaded ${saved} of ${files.length} resumes. ${firstError || `${skipped} ${skipped === 1 ? "was not a PDF" : "were not PDFs"}.`}` });
    setIsLoading(false);
    e.target.value = null; // Reset input
  };



  // how a match score was made, so a ranking that the skills column alone can't explain still makes sense
  const scoreWhy = (p, score) => {
    const bits = [`Skills ${p.skills} of 60`, `Resume fits the description ${p.fit} of 40`];
    if (p.title) bits.push(`Job title word in summary +${p.title}`);
    if (p.level) bits.push(`Same seniority +${p.level}`);
    const sum = p.skills + p.fit + p.title + p.level;
    const note = p.skills === 0 ? " (cut to 30% because no skills match)" : sum > score + 1 ? " (capped: no 100 while skills are missing)" : "";
    return `Score ${score} = ${bits.join(" · ")}${note}`;
  };
  const avgMatchScoreNum = candidates.length > 0 
    ? parseFloat((candidates.reduce((acc, c) => acc + c.similarity_score, 0) / candidates.length).toFixed(1))
    : 0;

  const STATUS_EMAIL = ["shortlisted", "accepted", "rejected"]; // the statuses the server emails about
  const STATUS_LABEL = { pending: "Pending", shortlisted: "Shortlisted", accepted: "Accepted", rejected: "Rejected" };
  const STATUS_TONE = { pending: "dim", shortlisted: "amber", accepted: "green", rejected: "red" };
  const totalApplicants = jobs.reduce((acc, j) => acc + (j.candidates_count || 0), 0);
  const isToday = (d) => d && new Date(d).toDateString() === new Date().toDateString();
  const fmtDay = (d) => (d ? new Date(d).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "—");
  const shownCandidates = candidates.filter((c) => (statusFilter === "all" ? (c.status || "pending") !== "rejected" : (c.status || "pending") === statusFilter));

  // the create and edit forms are the same fields
  const jobModal = ({ title, form, setForm, onSubmit, onClose, prefix, submitLabel, busyLabel, Icon }) => (
    <motion.div className="cc-modal-overlay" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}
      onClick={(e) => e.target === e.currentTarget && onClose()} onKeyDown={(e) => e.key === "Escape" && onClose()}>
      <motion.div className="cc-modal" role="dialog" aria-modal="true" aria-labelledby={`${prefix}-title`}
        initial={{ y: 12, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 12, opacity: 0 }} transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}>
        <div className="cc-modal-head">
          <h2 id={`${prefix}-title`}>{title}</h2>
          <button type="button" className="btn btn-ghost btn-sm" aria-label="Close" onClick={onClose} autoFocus><X size={18} /></button>
        </div>
        <form onSubmit={onSubmit}>
          <div className="cc-form-row">
            <div className="form-group">
              <label className="form-label" htmlFor={`${prefix}-title-in`}>Job title</label>
              <input id={`${prefix}-title-in`} type="text" className="form-input" placeholder="e.g. Data Analyst Intern" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor={`${prefix}-company`}>Company</label>
              <input id={`${prefix}-company`} type="text" className="form-input" value={form.company} onChange={(e) => setForm({ ...form, company: e.target.value })} required />
            </div>
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor={`${prefix}-description`}>Description</label>
            <textarea id={`${prefix}-description`} className="form-textarea" placeholder="The role, what they'll do, and the skills it needs. Required skills are read from this." value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} required />
          </div>
          <div className="cc-form-row">
            <div className="form-group">
              <label className="form-label" htmlFor={`${prefix}-location`}>Location</label>
              <input id={`${prefix}-location`} type="text" className="form-input" placeholder="e.g. Bengaluru or Remote" value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor={`${prefix}-type`}>Job type</label>
              <select id={`${prefix}-type`} className="form-select" value={form.job_type} onChange={(e) => setForm({ ...form, job_type: e.target.value })}>
                <option value="full-time">Full-time</option>
                <option value="part-time">Part-time</option>
                <option value="contract">Contract</option>
                <option value="internship">Internship</option>
              </select>
            </div>
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor={`${prefix}-exp`}>Experience required</label>
            <input id={`${prefix}-exp`} type="text" className="form-input" placeholder="e.g. 0-1 years" value={form.experience_required} onChange={(e) => setForm({ ...form, experience_required: e.target.value })} />
          </div>
          <div className="cc-modal-actions">
            <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={isLoading}>
              {isLoading ? busyLabel : <><Icon size={16} aria-hidden="true" />{submitLabel}</>}
            </button>
          </div>
        </form>
      </motion.div>
    </motion.div>
  );

  const tabs = [
    { id: "jobs", label: "Job postings" },
    { id: "candidates", label: "Candidates" },
  ];

  return (
    <DashShell tabs={tabs} active={activeTab} onChange={setActiveTab} userName={user?.name}>
      {activeTab === "jobs" && (
        <>
          <div className="cc-title">
            <div>
              <h1>Job postings</h1>
              <p>{jobList === null ? "— open · — applicants." : `${jobs.length} open · ${totalApplicants} applicant${totalApplicants === 1 ? "" : "s"}.`} Open a posting to see its applicants ranked.</p>
            </div>
            <div className="cc-actions">
              <button type="button" className="btn btn-primary" onClick={() => setShowCreateJob(true)}><Plus size={16} aria-hidden="true" />Post a job</button>
            </div>
          </div>

          <div className="board-frame">
            <div className="board-scroll">
              <table className="board">
                <caption>Postings</caption>
                <thead>
                  <tr>
                    <th scope="col" className="opt">Posted</th><th scope="col">Role</th><th scope="col" className="opt">City</th>
                    <th scope="col" className="opt">Type</th><th scope="col">Applicants</th><th scope="col" className="acts"><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.length === 0 && <tr className="empty"><td colSpan={6}>{loadFailed ? "Couldn't load your postings. Refresh to try again." : jobList === null ? "Loading your postings…" : "No postings yet. Press Post a job to add your first role."}</td></tr>}
                  {jobs.map((job) => (
                    <tr key={job.job_id} className={selectedJob?.job_id === job.job_id ? "row-open" : undefined}>
                      <td className={`opt ${isToday(job.created_at) ? "amber" : "dim"}`}>
                        {isToday(job.created_at) ? <><span className="lamp" aria-hidden="true" />New</> : fmtDay(job.created_at)}
                      </td>
                      <td className="wrap">
                        <button type="button" className="rowlink" onClick={() => openJob(job)} aria-label={`${job.title} at ${job.company}: open ranked applicants`}>
                          <span className="main">{job.title}</span><span className="sub">{job.company}{job.experience_required ? ` · ${job.experience_required}` : ""}</span>
                          {job.live === false && <span className="sub amber">Waiting for approval: candidates see this job once IntelliHire approves your account</span>}
                        </button>
                      </td>
                      <td className="opt wrap dim" style={{ maxWidth: 200 }}>{job.location || "—"}</td>
                      <td className="opt dim">{job.job_type}</td>
                      <td className="num"><Flap value={job.candidates_count || 0} /></td>
                      <td className="acts">
                        <button type="button" className="bbtn" onClick={(e) => handleEditJobClick(e, job)} aria-label={`Edit ${job.title}`}><Edit size={14} aria-hidden="true" /><span className="lbl">Edit</span></button>
                        <button type="button" className="bbtn warn" onClick={(e) => handleDeleteJob(e, job.job_id)} aria-label={`Delete ${job.title}`}><Trash2 size={14} aria-hidden="true" /><span className="lbl">Delete</span></button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <AnimatePresence>
            {showCreateJob && jobModal({ title: "Post a job", form: jobForm, setForm: setJobForm, onSubmit: handleCreateJob, onClose: () => setShowCreateJob(false), prefix: "create-job", submitLabel: "Post job", busyLabel: "Posting…", Icon: Plus })}
            {showEditJob && jobModal({ title: "Edit posting", form: editJobForm, setForm: setEditJobForm, onSubmit: submitEditJob, onClose: () => setShowEditJob(false), prefix: "edit-job", submitLabel: "Save changes", busyLabel: "Saving…", Icon: Edit })}
          </AnimatePresence>
        </>
      )}

      {activeTab === "candidates" && (
        selectedJob ? (
          <>
            <div className="cc-title">
              <div>
                <h1>{selectedJob.title}</h1>
                <p>{selectedJob.company}{selectedJob.location ? ` · ${selectedJob.location}` : ""} · {candidates.length} applicant{candidates.length === 1 ? "" : "s"}{candidates.length > 0 ? ` · average match ${Math.round(avgMatchScoreNum)}` : ""}</p>
              </div>
              <div className="cc-actions">
                {/* these CVs belong to people without an account here, so the recruiter confirms they agreed */}
                <label className="cc-consent"><input type="checkbox" checked={cvConsent} onChange={(e) => setCvConsent(e.target.checked)} />
                  These people agreed to share their CVs with me. PDFs up to 10 MB each.</label>
                <input type="file" id="batch-upload" multiple accept=".pdf" onChange={handleBatchUpload} className="sr-only" disabled={isLoading || !cvConsent} />
                <label htmlFor="batch-upload" className="btn btn-secondary" aria-disabled={isLoading || !cvConsent} style={{ cursor: isLoading || !cvConsent ? "not-allowed" : "pointer", opacity: cvConsent ? 1 : 0.5 }}><Upload size={16} aria-hidden="true" />Add resumes (PDF)</label>
              </div>
            </div>

            <div className="cc-toolbar">
              <label className="cc-field" htmlFor="status-filter">Show
                <select id="status-filter" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                  <option value="all">All active</option>
                  <option value="pending">Pending</option>
                  <option value="shortlisted">Shortlisted</option>
                  <option value="accepted">Accepted</option>
                  <option value="rejected">Rejected</option>
                </select>
              </label>
              <p className="cc-note">Shortlist, Accept and Reject email the candidate after 30 seconds, so a mis-click can be undone.</p>
            </div>

            <div className="board-frame" aria-busy={isLoading}>
              <div className="board-scroll">
                <table className="board">
                  <caption>Ranked by match</caption>
                  <thead>
                    <tr>
                      <th scope="col" className="opt">#</th><th scope="col">Match</th><th scope="col">Candidate</th>
                      <th scope="col" className="opt">Skills</th><th scope="col">Status</th><th scope="col" className="acts wide"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {isLoading && <tr className="empty"><td colSpan={6}><span className="lamp" aria-hidden="true" />Reading and ranking resumes…</td></tr>}
                    {!isLoading && shownCandidates.length === 0 && (
                      <tr className="empty"><td colSpan={6}>{candidates.length ? "No candidates at this status." : "No applicants yet. Add resumes, or wait for candidates to apply."}</td></tr>
                    )}
                    {!isLoading && shownCandidates.map((c, index) => {
                      const status = c.status || "pending";
                      const key = c.resume_id;
                      const open = openRow === key;
                      const score = Math.round(c.similarity_score);
                      const who = c.name || `candidate ${c.resume_id.substring(0, 6)}`;
                      const actions = (
                        <>
                          {c.user_id !== "recruiter_upload" && <button type="button" className="bbtn" onClick={() => { setOpenRow(key); setDraft({ id: key, text: "" }); }} aria-label={`Message ${who}`}><Mail size={14} aria-hidden="true" /><span className="lbl">Message</span></button>}
                          <button type="button" className="bbtn" onClick={() => viewCv(c.resume_id)} aria-label={`View CV of ${c.name || `candidate ${c.resume_id.substring(0, 6)}`}`}><FileText size={14} aria-hidden="true" /><span className="lbl">CV</span></button>
                          {status !== "shortlisted" && status !== "accepted" && <button type="button" className="bbtn" onClick={() => handleStatusUpdate(c.resume_id, "shortlisted")} aria-label={`Shortlist ${c.name || `candidate ${c.resume_id.substring(0, 6)}`}`}><Award size={14} aria-hidden="true" /><span className="lbl">Shortlist</span></button>}
                          {status !== "accepted" && <button type="button" className="bbtn go" onClick={() => handleStatusUpdate(c.resume_id, "accepted")} aria-label={`Accept ${c.name || `candidate ${c.resume_id.substring(0, 6)}`}`}><ThumbsUp size={14} aria-hidden="true" /><span className="lbl">Accept</span></button>}
                          {status !== "rejected" && <button type="button" className="bbtn warn" onClick={() => handleStatusUpdate(c.resume_id, "rejected")} aria-label={`Reject ${c.name || `candidate ${c.resume_id.substring(0, 6)}`}`}><X size={14} aria-hidden="true" /><span className="lbl">Reject</span></button>}
                        </>
                      );
                      return (
                        <React.Fragment key={key}>
                          <tr className={open ? "row-open" : undefined}>
                            <td className="opt dim num">{String(index + 1).padStart(2, "0")}</td>
                            <td className={`num ${scoreTone(score)}`}><Flap value={score} /></td>
                            <td className="wrap">
                              <button type="button" className="rowlink" aria-expanded={open} onClick={() => setOpenRow(open ? null : key)}>
                                <span className="main">{c.name || `Candidate ${c.resume_id.substring(0, 6)}`}</span><span className="sub">{c.filename}</span>
                              </button>
                            </td>
                            <td className="opt dim">{c.matched_skills.length} of {c.matched_skills.length + c.missing_skills.length}</td>
                            <td className={STATUS_TONE[status]}><Flap value={STATUS_LABEL[status] || status} cells /></td>
                            <td className="acts wide">{actions}</td>
                          </tr>
                          {open && (
                            <tr className="detail"><td colSpan={6}>
                              {c.parts && <p className="why">{scoreWhy(c.parts, score)}</p>}
                              <p>{c.matched_skills.map((s) => <span key={s} className="btag have">{skillName(s)}</span>)}</p>
                              {c.missing_skills.length > 0 && <p>{c.missing_skills.map((s) => <span key={s} className="btag need">{skillName(s)}</span>)}</p>}
                              <p className="phone-acts">{actions}</p>
                              {draft?.id === key && (
                                <form className="compose" onSubmit={(e) => sendMessage(e, c)}>
                                  <label htmlFor={`msg-${key}`}>Message to {who}</label>
                                  <textarea id={`msg-${key}`} rows={4} maxLength={2000} required autoFocus disabled={draft.sending}
                                    value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
                                  <p className="cc-note">Sent by email from IntelliHire. Your email stays private and the candidate can't reply to it, so include how to reach you, such as a meeting link. {draft.text.length}/2000</p>
                                  <p>
                                    <button type="submit" className="bbtn go" disabled={draft.sending || !draft.text.trim()}><Mail size={14} aria-hidden="true" /><span className="lbl">{draft.sending ? "Sending…" : "Send"}</span></button>{" "}
                                    <button type="button" className="bbtn" onClick={() => setDraft(null)}><span className="lbl">Cancel</span></button>
                                  </p>
                                </form>
                              )}
                            </td></tr>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        ) : (
          <div className="cc-panel cc-empty">
            <h3>Pick a posting first</h3>
            <p>Applicants are ranked per job. Open one from Job postings.</p>
            <button type="button" className="btn btn-primary" onClick={() => setActiveTab("jobs")}>Go to job postings</button>
          </div>
        )
      )}

      <Notice notice={notice} onClose={() => setNotice(null)} />
    </DashShell>
  );
};

export default RecruiterDashboard;
