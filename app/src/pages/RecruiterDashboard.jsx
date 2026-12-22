import React, { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Plus, X, Edit, Trash2, Award, Upload, FileText, ThumbsUp, Mail, Download } from "lucide-react";
import { Notice } from "../components/Notice";
import { DashShell, Flap, scoreTone } from "../components/Concourse";
import { jobsAPI, resumeAPI, errorMessage } from "../services/api";
import { skillName } from "../lib/skills";
import { download } from "../lib/download";
import { asUtc } from "../lib/dates";
import { keepTabInside } from "../lib/dialog";

const WAIT_DAYS = 7; // a pending applicant waiting longer is flagged
const daysSince = (d) => (d ? Math.floor((Date.now() - asUtc(d)) / 86400000) : null);
// a leading = + - @ would run as a formula when the file is opened in Excel or Sheets
const csvCell = (v) => {
  const s = String(v ?? "");
  return `"${(/^[=+\-@\t\r]/.test(s) ? `'${s}` : s).replace(/"/g, '""')}"`;
};

const RecruiterDashboard = () => {
  const [user, setUser] = useState(null);
  const [notices, setNotices] = useState([]);
  // A change whose email can still be stopped keeps its message, so rejecting a second person does not take away the
  // first one's Undo (the last 3; anyone can also be moved back from the status filter).
  const setNotice = (n) => setNotices((list) => [
    ...list.filter((x) => x.until > Date.now() && !x.ids.some((id) => n.ids?.includes(id))).slice(-2), n]);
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
  const savedJobForm = useRef(null); // the job as it was when its edit form opened
  const [isLoading, setIsLoading] = useState(false);
  const [listFailed, setListFailed] = useState(false);
  const openJobId = useRef(null); // the job on screen now, so a slow answer about another one is not shown under it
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
  const [noteDraft, setNoteDraft] = useState(null); // { id, text, saving } for the private note being edited
  const [selected, setSelected] = useState([]); // resume ids ticked for a bulk change
  const [changing, setChanging] = useState(false);
  const [skillFilter, setSkillFilter] = useState("");
  const [minScore, setMinScore] = useState("");
  const [blind, setBlind] = useState(() => localStorage.getItem("blindScreening") === "1");
  useEffect(() => { localStorage.setItem("blindScreening", blind ? "1" : "0"); }, [blind]);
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
    if (openJobId.current !== jobId) return; // an upload finished after another job was opened
    setIsLoading(true);
    setListFailed(false);
    try {
      const response = await jobsAPI.getCandidates(jobId);
      if (openJobId.current !== jobId) return;
      setCandidates(response.data.candidates);
      setSelected([]);
    } catch (error) {
      if (openJobId.current !== jobId) return;
      setListFailed(true);
      setNotice({ type: "error", text: errorMessage(error, "Couldn't load candidates for this job. Try again.") });
    } finally {
      if (openJobId.current === jobId) setIsLoading(false);
    }
  };

  // Changes the list only while that job is still on screen: the same person can be on two jobs' lists.
  const patchList = (jobId, change) => { if (openJobId.current === jobId) setCandidates(change); };

  const openJob = (job) => {
    if (job.job_id !== openJobId.current) { setStatusFilter("all"); setSkillFilter(""); setMinScore(""); } // they were for the last job
    openJobId.current = job.job_id;
    setSelectedJob(job);
    setCandidates([]); setDraft(null); setNoteDraft(null); setOpenRow(null); // nothing of the last job stays
    fetchCandidates(job.job_id);
    setActiveTab("candidates");
  };

  // changes: { resumeId: status }. One request at a time, which also keeps a bulk change under the API's rate limit.
  const changeStatus = async (changes, undoing = false) => {
    const started = Date.now();
    const ids = Object.keys(changes);
    const previous = Object.fromEntries(ids.map((id) => [id, candidates.find((x) => x.resume_id === id)?.status || "pending"]));
    const done = [];
    let failure = null, delay = 0;
    setChanging(true);
    for (const id of ids) {
      try {
        delay = (await jobsAPI.updateCandidateStatus(selectedJob.job_id, id, changes[id])).data.email_delay;
        done.push(id);
      } catch (error) {
        if (error.response?.status === 404) patchList(selectedJob.job_id, (list) => list.filter((x) => x.resume_id !== id)); // withdrew since the list loaded
        failure = failure || errorMessage(error, "Couldn't update the candidate's status. Try again in a moment.");
      }
    }
    setTimeout(() => setChanging(false), 800); // the rows move now: the second half of a double-click would land on someone else
    const now = new Date().toISOString();
    patchList(selectedJob.job_id, (list) => list.map((x) => (done.includes(x.resume_id) ? { ...x, status: changes[x.resume_id], status_at: now } : x)));
    setSelected([]);
    if (failure) return setNotice({ type: "error", text: done.length ? `Updated ${done.length} of ${ids.length}. ${failure}` : failure });
    if (!done.length) return;
    const one = done.length === 1 ? candidates.find((x) => x.resume_id === done[0]) : null;
    const who = one ? displayName(one) : `${done.length} candidates`;
    const label = STATUS_LABEL[changes[done[0]]].toLowerCase();
    if (undoing) return setNotice({ type: "success", text: one ? `Undone. ${who} is back to ${label}.` : `Undone. ${who} are back where they were.` });
    const emailed = done.filter((id) => candidates.find((x) => x.resume_id === id)?.user_id !== "recruiter_upload").length;
    const mails = emailed && delay && STATUS_EMAIL.includes(changes[done[0]]);
    const they = emailed === done.length ? "They" : `${emailed} of them`;
    // The server waits `delay` seconds from each change before emailing; Undo closes a little sooner so it always lands in time.
    const left = mails ? delay * 1000 - (Date.now() - started) - 5000 : 5000;
    const undo = { label: "Undo", onClick: () => changeStatus(Object.fromEntries(done.map((id) => [id, previous[id]])), true) };
    if (left <= 0) return setNotice({ type: "success", text: `${who}: ${label}. ${emailed === done.length ? "They're" : `${emailed} of them ${emailed === 1 ? "is" : "are"}`} being emailed now.` });
    setNotice(mails
      ? { type: "success", until: Date.now() + left, ms: left, action: undo, ids: done,
          text: (s) => `${who}: ${label}. ${they} will be emailed unless you undo within ${s} second${s === 1 ? "" : "s"}.` }
      : { type: "success", text: `${who}: ${label}.`, ms: left, action: undo });
  };

  const saveNote = async (e, c) => {
    e.preventDefault();
    setNoteDraft({ ...noteDraft, saving: true });
    try {
      const { data } = await jobsAPI.saveNote(selectedJob.job_id, c.resume_id, noteDraft.text);
      patchList(selectedJob.job_id, (list) => list.map((x) => (x.resume_id === c.resume_id ? { ...x, note: data.note } : x)));
      setNoteDraft(null);
      setNotice({ type: "success", text: "Note saved." });
    } catch (error) {
      setNoteDraft((d) => d && { ...d, saving: false });
      setNotice({ type: "error", text: errorMessage(error, "Couldn't save the note. Try again.") });
    }
  };

  const exportCsv = () => {
    const header = ["Rank", "Candidate", "File", "Match", "Status", "Matched skills", "Missing skills", "Private note"];
    const rows = shownCandidates.map((c, i) => [i + 1, displayName(c), blind ? "" : c.filename, Math.round(c.similarity_score),
      STATUS_LABEL[c.status || "pending"], c.matched_skills.map(skillName).join("; "), c.missing_skills.map(skillName).join("; "), c.note || ""]);
    download("\ufeff" + [header, ...rows].map((r) => r.map(csvCell).join(",")).join("\r\n"),  // the BOM makes Excel read UTF-8
      `${selectedJob.title.replace(/[^\w-]+/g, "-")}-applicants.csv`, "text/csv;charset=utf-8");
  };
  

  const sendMessage = async (e, c) => {
    e.preventDefault();
    setDraft({ ...draft, sending: true });
    try {
      await jobsAPI.messageCandidate(selectedJob.job_id, c.resume_id, draft.text);
      setDraft(null);
      setNotice({ type: "success", text: `Message sent to ${displayName(c)}.` });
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
      setNotice({ type: "error", text: errorMessage(error, "Couldn't post this job. Fill in the title, company and description, then try again.") });
    } finally {
      setIsLoading(false);
    }
  };

  const handleEditJobClick = (e, job) => {
    e.stopPropagation();
    setEditingJobId(job.job_id);
    savedJobForm.current = {
      title: job.title || "",
      company: job.company || "",
      description: job.description || "",
      location: job.location || "",
      job_type: job.job_type || "full-time",
      experience_required: job.experience_required || "",
    };
    setEditJobForm(savedJobForm.current);
    setShowEditJob(true);
  };
  // "Post a job" needs no such question: its form keeps what was typed until it is posted.
  const closeEditJob = () => {
    if (Object.keys(editJobForm).some((k) => editJobForm[k] !== savedJobForm.current[k])
      && !window.confirm("Close without saving your changes to this job?")) return;
    setShowEditJob(false);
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
      setNotice({ type: "error", text: errorMessage(error, "Couldn't save your changes. Fill in the title, company and description, then try again.") });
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

  const removeCv = async (c) => {
    if (!window.confirm(`Delete ${displayName(c)}'s CV from this job? This can't be undone.`)) return;
    try {
      await jobsAPI.removeCandidate(selectedJob.job_id, c.resume_id);
      patchList(selectedJob.job_id, (list) => list.filter((x) => x.resume_id !== c.resume_id));
      setNotice({ type: "success", text: "CV deleted." });
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't delete this CV. Try again.") });
    }
  };

  const viewCv = async (resumeId) => {
    const tab = window.open("", "_blank");
    if (!tab) return setNotice({ type: "error", text: "Your browser blocked the new tab. Allow pop-ups for this site to open CVs." });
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
  const isToday = (d) => d && asUtc(d).toDateString() === new Date().toDateString();
  const fmtDay = (d) => (d ? asUtc(d).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "—");
  // the last characters of the id: the first ones are a timestamp, the same for CVs added together
  const anon = (c) => `Candidate ${c.resume_id.slice(-5).toUpperCase()}`;
  const displayName = (c) => (blind ? anon(c) : c.name || anon(c));
  const skillQuery = skillFilter.trim().toLowerCase();
  const shownCandidates = candidates.filter((c) => {
    const status = c.status || "pending";
    return (statusFilter === "all" ? status !== "rejected" : status === statusFilter)
      && (!minScore || c.similarity_score >= Number(minScore))
      && (!skillQuery || c.matched_skills.some((s) => s.includes(skillQuery) || skillName(s).toLowerCase().includes(skillQuery)));
  });
  const countAt = (status) => candidates.filter((c) => (c.status || "pending") === status).length;
  const longWaits = candidates.filter((c) => (c.status || "pending") === "pending" && daysSince(c.applied_at || c.status_at) >= WAIT_DAYS).length;
  const picked = shownCandidates.filter((c) => selected.includes(c.resume_id)).map((c) => c.resume_id);
  const pickAll = (status) => changeStatus(Object.fromEntries(picked.map((id) => [id, status])));

  // the create and edit forms are the same fields
  const jobModal = ({ title, form, setForm, onSubmit, onClose, prefix, submitLabel, busyLabel, Icon }) => (
    <motion.div className="cc-modal-overlay" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}
      onClick={(e) => e.target === e.currentTarget && onClose()} onKeyDown={(e) => (e.key === "Escape" ? onClose() : keepTabInside(e, e.currentTarget))}>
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
              <input id={`${prefix}-title-in`} type="text" className="form-input" placeholder="e.g. Data Analyst Intern" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required maxLength={200} pattern=".*\S.*" title="The job title" />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor={`${prefix}-company`}>Company</label>
              <input id={`${prefix}-company`} type="text" className="form-input" value={form.company} onChange={(e) => setForm({ ...form, company: e.target.value })} required maxLength={200} pattern=".*\S.*" title="The company's name" />
            </div>
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor={`${prefix}-description`}>Description</label>
            <textarea id={`${prefix}-description`} className="form-textarea" placeholder="The role, what they'll do, and the skills it needs. Required skills are read from this." value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} required maxLength={20000} />
          </div>
          <div className="cc-form-row">
            <div className="form-group">
              <label className="form-label" htmlFor={`${prefix}-location`}>Location</label>
              <input id={`${prefix}-location`} type="text" className="form-input" placeholder="e.g. Bengaluru or Remote" value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} maxLength={200} />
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
            <input id={`${prefix}-exp`} type="text" className="form-input" placeholder="e.g. 0-1 years" value={form.experience_required} onChange={(e) => setForm({ ...form, experience_required: e.target.value })} maxLength={200} />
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
            {showEditJob && jobModal({ title: "Edit posting", form: editJobForm, setForm: setEditJobForm, onSubmit: submitEditJob, onClose: closeEditJob, prefix: "edit-job", submitLabel: "Save changes", busyLabel: "Saving…", Icon: Edit })}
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
              <div className="cc-seg" role="group" aria-label="Show status">
                {[["all", "All active"], ...Object.entries(STATUS_LABEL)].map(([id, label]) => (
                  <button key={id} type="button" aria-pressed={statusFilter === id} onClick={() => setStatusFilter(id)}>
                    {label}<em>{id === "all" ? candidates.length - countAt("rejected") : countAt(id)}</em>
                  </button>
                ))}
              </div>
              {longWaits > 0 && <p className="cc-note"><b>{longWaits}</b> pending for over {WAIT_DAYS} days.</p>}
            </div>
            <div className="cc-toolbar">
              <label className="cc-field" htmlFor="skill-filter">Has skill
                <input id="skill-filter" type="search" placeholder="e.g. Python" value={skillFilter} onChange={(e) => setSkillFilter(e.target.value)} />
              </label>
              <label className="cc-field" htmlFor="min-score">Match at least
                <input id="min-score" type="number" min="0" max="100" inputMode="numeric" style={{ width: 110 }} placeholder="0"
                  value={minScore} onChange={(e) => setMinScore(e.target.value)} />
              </label>
              <label className="cc-consent"><input type="checkbox" checked={blind} onChange={(e) => setBlind(e.target.checked)} />
                Hide names and file names while ranking. The CV still shows them.</label>
              <button type="button" className="btn btn-secondary" onClick={exportCsv} disabled={!shownCandidates.length}>
                <Download size={16} aria-hidden="true" />Export CSV</button>
            </div>
            <p className="cc-note">Shortlist, Accept and Reject email the candidate after 30 seconds, so a mis-click can be undone.</p>
            {picked.length > 0 && (
              <div className="cc-toolbar cc-bulk" role="group" aria-label="Change the selected candidates">
                <b>{picked.length} selected</b>
                <button type="button" className="btn btn-secondary btn-sm" disabled={changing} onClick={() => pickAll("shortlisted")}><Award size={14} aria-hidden="true" />Shortlist</button>
                <button type="button" className="btn btn-secondary btn-sm" disabled={changing} onClick={() => pickAll("rejected")}><X size={14} aria-hidden="true" />Reject</button>
                <button type="button" className="btn btn-ghost btn-sm" disabled={changing} onClick={() => setSelected([])}>Clear</button>
                {changing && <span className="cc-note">Updating…</span>}
              </div>
            )}

            <div className="board-frame" aria-busy={isLoading}>
              <div className="board-scroll">
                <table className="board">
                  <caption>Ranked by match</caption>
                  <thead>
                    <tr>
                      <th scope="col" className="sel">
                        <input type="checkbox" aria-label="Select every candidate shown" disabled={!shownCandidates.length}
                          checked={picked.length > 0 && picked.length === shownCandidates.length}
                          onChange={(e) => setSelected(e.target.checked ? shownCandidates.map((c) => c.resume_id) : [])} />
                      </th>
                      <th scope="col" className="opt">#</th><th scope="col">Match</th><th scope="col">Candidate</th>
                      <th scope="col" className="opt">Skills</th><th scope="col">Status</th><th scope="col" className="acts wide"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {isLoading && <tr className="empty"><td colSpan={7}><span className="lamp" aria-hidden="true" />Reading and ranking resumes…</td></tr>}
                    {!isLoading && shownCandidates.length === 0 && (
                      <tr className="empty"><td colSpan={7}>{listFailed ? "Couldn't load the applicants. Open this job again to retry." : candidates.length ? "No candidates match these filters." : "No applicants yet. Add resumes, or wait for candidates to apply."}</td></tr>
                    )}
                    {!isLoading && shownCandidates.map((c, index) => {
                      const status = c.status || "pending";
                      const key = c.resume_id;
                      const open = openRow === key;
                      const score = Math.round(c.similarity_score);
                      const who = displayName(c);
                      const waited = status === "pending" ? daysSince(c.applied_at || c.status_at) : null;
                      const noteText = noteDraft?.id === key ? noteDraft.text : c.note || "";
                      const actions = (
                        <>
                          {c.user_id !== "recruiter_upload" && <button type="button" className="bbtn" onClick={() => { setOpenRow(key); setDraft({ id: key, text: "" }); }} aria-label={`Message ${who}`}><Mail size={14} aria-hidden="true" /><span className="lbl">Message</span></button>}
                          <button type="button" className="bbtn" onClick={() => viewCv(c.resume_id)} aria-label={`View CV of ${who}`}><FileText size={14} aria-hidden="true" /><span className="lbl">CV</span></button>
                          {status !== "shortlisted" && status !== "accepted" && <button type="button" className="bbtn" disabled={changing} onClick={() => changeStatus({ [key]: "shortlisted" })} aria-label={`Shortlist ${who}`}><Award size={14} aria-hidden="true" /><span className="lbl">Shortlist</span></button>}
                          {status !== "accepted" && <button type="button" className="bbtn go" disabled={changing} onClick={() => changeStatus({ [key]: "accepted" })} aria-label={`Accept ${who}`}><ThumbsUp size={14} aria-hidden="true" /><span className="lbl">Accept</span></button>}
                          {status !== "rejected" && <button type="button" className="bbtn warn" disabled={changing} onClick={() => changeStatus({ [key]: "rejected" })} aria-label={`Reject ${who}`}><X size={14} aria-hidden="true" /><span className="lbl">Reject</span></button>}
                        </>
                      );
                      return (
                        <React.Fragment key={key}>
                          <tr className={open ? "row-open" : undefined}>
                            <td className="sel"><input type="checkbox" aria-label={`Select ${who}`} checked={selected.includes(key)}
                              onChange={(e) => setSelected((list) => (e.target.checked ? [...list, key] : list.filter((id) => id !== key)))} /></td>
                            <td className="opt dim num">{String(index + 1).padStart(2, "0")}</td>
                            <td className={`num ${scoreTone(score)}`}><Flap value={score} /></td>
                            <td className="wrap">
                              <button type="button" className="rowlink" aria-expanded={open} onClick={() => setOpenRow(open ? null : key)}>
                                <span className="main">{who}</span>{!blind && <span className="sub">{c.filename}</span>}
                                {waited > 0 && <span className={`sub ${waited >= WAIT_DAYS ? "amber" : ""}`}>Waiting {waited} day{waited === 1 ? "" : "s"}</span>}
                                {c.note && <span className="sub">Note: {c.note.length > 60 ? `${c.note.slice(0, 60)}…` : c.note}</span>}
                              </button>
                            </td>
                            <td className="opt dim">{c.matched_skills.length} of {c.matched_skills.length + c.missing_skills.length}</td>
                            <td className={STATUS_TONE[status]}><Flap value={STATUS_LABEL[status] || status} cells /></td>
                            <td className="acts wide">{actions}</td>
                          </tr>
                          {open && (
                            <tr className="detail"><td colSpan={7}>
                              {c.parts && <p className="why">{scoreWhy(c.parts, score)}</p>}
                              <p>{c.matched_skills.map((s) => <span key={s} className="btag have">{skillName(s)}</span>)}</p>
                              {c.missing_skills.length > 0 && <p>{c.missing_skills.map((s) => <span key={s} className="btag need">{skillName(s)}</span>)}</p>}
                              <p className="phone-acts">{actions}</p>
                              {c.user_id === "recruiter_upload" && <p><button type="button" className="bbtn warn" onClick={() => removeCv(c)}><Trash2 size={14} aria-hidden="true" /><span className="lbl">Delete this CV</span></button></p>}
                              <form className="compose" onSubmit={(e) => saveNote(e, c)}>
                                <label htmlFor={`note-${key}`}>Private note</label>
                                <textarea id={`note-${key}`} rows={2} maxLength={2000} disabled={noteDraft?.id === key && noteDraft.saving}
                                  value={noteText} onChange={(e) => setNoteDraft({ id: key, text: e.target.value })} />
                                <p className="cc-note">Only you see this, never the candidate. It's deleted with the job.</p>
                                <p><button type="submit" className="bbtn" disabled={noteDraft?.id !== key || noteDraft.saving || noteText === (c.note || "")}>
                                  <span className="lbl">{noteDraft?.id === key && noteDraft.saving ? "Saving…" : "Save note"}</span></button></p>
                              </form>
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

      <Notice notice={notices} onClose={(n) => setNotices((list) => list.filter((x) => x !== n))} />
    </DashShell>
  );
};

export default RecruiterDashboard;
