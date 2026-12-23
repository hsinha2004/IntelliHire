import React, { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Plus, X, Edit, Trash2, Award, Upload, FileText, ThumbsUp, Mail, Download, Lock, Unlock, Undo2 } from "lucide-react";
import { Notice } from "../components/Notice";
import Messages from "../components/Messages";
import { DashShell, Flap, scoreTone } from "../components/Concourse";
import { accountAPI, jobsAPI, resumeAPI, errorMessage, MAX_PDF_BYTES } from "../services/api";
import { skillName } from "../lib/skills";
import { yearsText } from "../lib/years";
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
  const [selectedId, setSelectedId] = useState(null);
  const selectedJob = jobs.find((j) => j.job_id === selectedId); // from the list, so an edit shows here too
  const [approved, setApproved] = useState(null); // null until known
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
  const [isLoading, setIsLoading] = useState(false); // the applicants
  const [saving, setSaving] = useState(false); // a job
  const [uploading, setUploading] = useState(false);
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
  // By resume id, so sending or saving one never clears what is typed for somebody else.
  const [drafts, setDrafts] = useState({}); // messages being written; "" shows the empty box
  const [notes, setNotes] = useState({}); // private notes being edited
  const [savingNote, setSavingNote] = useState(null);
  const [groupMessage, setGroupMessage] = useState(null); // one message for everyone ticked; null while its box is shut
  const [selected, setSelected] = useState([]); // resume ids ticked for a bulk change
  const [changing, setChanging] = useState(false);
  const [skillFilter, setSkillFilter] = useState("");
  const [minScore, setMinScore] = useState("");
  const [onlyMust, setOnlyMust] = useState(false);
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
    accountAPI.get().then((res) => setApproved(res.data.approved), () => {}); // the server refuses in any case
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

  // Read again on every visit, so counts, replies and scores follow what happened meanwhile.
  useEffect(() => {
    if (activeTab === "jobs") fetchJobs();
    else if (selectedId) fetchCandidates(selectedId);
  }, [activeTab, selectedId]);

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

  const patchCandidate = (jobId, resumeId, change) =>
    patchList(jobId, (list) => list.map((x) => (x.resume_id === resumeId ? { ...x, ...change } : x)));

  const openJob = (job) => {
    if (job.job_id !== openJobId.current) { // nothing of the last job stays, and its CVs' consent is not this one's
      setStatusFilter("all"); setSkillFilter(""); setMinScore(""); setOnlyMust(false); setCvConsent(false);
      setCandidates([]); setDrafts({}); setNotes({}); setOpenRow(null); setGroupMessage(null);
    }
    openJobId.current = job.job_id;
    setSelectedId(job.job_id);
    setActiveTab("candidates");
  };

  // changes: { resumeId: status }. One request at a time, which also keeps a bulk change under the API's rate limit.
  const changeStatus = async (changes, undoing = false) => {
    const started = Date.now();
    const ids = Object.keys(changes);
    const previous = Object.fromEntries(ids.map((id) => [id, candidates.find((x) => x.resume_id === id)?.status || "pending"]));
    const done = [];
    let failure = null, delay = 0, gone = false;
    setChanging(true);
    for (const id of ids) {
      try {
        delay = (await jobsAPI.updateCandidateStatus(selectedJob.job_id, id, changes[id])).data.email_delay;
        done.push(id);
      } catch (error) {
        gone = gone || error.response?.status === 404; // withdrew since the list loaded, or applied again with another resume
        failure = failure || errorMessage(error, "Couldn't update the candidate's status. Try again in a moment.");
      }
    }
    setTimeout(() => setChanging(false), 800); // the rows move now: the second half of a double-click would land on someone else
    const now = new Date().toISOString();
    patchList(selectedJob.job_id, (list) => list.map((x) => (done.includes(x.resume_id) ? { ...x, status: changes[x.resume_id], status_at: now } : x)));
    setSelected([]);
    if (gone) fetchCandidates(selectedJob.job_id);
    if (!done.length) return failure && setNotice({ type: "error", text: failure });
    // some may have failed: the others were changed, so they still get their Undo
    const type = failure ? "error" : "success";
    const partly = failure ? `Changed ${done.length} of ${ids.length}. ${failure} ` : "";
    const one = done.length === 1 ? candidates.find((x) => x.resume_id === done[0]) : null;
    const who = one ? displayName(one) : `${done.length} candidates`;
    const label = STATUS_LABEL[changes[done[0]]].toLowerCase();
    if (undoing) return setNotice({ type, text: partly + (one ? `Undone. ${who} is back to ${label}.` : `Undone. ${who} are back where they were.`) });
    const mails = delay && STATUS_EMAIL.includes(changes[done[0]]) && done.some((id) => candidates.find((x) => x.resume_id === id)?.user_id !== "recruiter_upload");
    // The server waits `delay` seconds from each change before emailing; Undo closes a little sooner so it always lands in time.
    const left = mails ? delay * 1000 - (Date.now() - started) - 5000 : 5000;
    const undo = { label: "Undo", onClick: () => changeStatus(Object.fromEntries(done.map((id) => [id, previous[id]])), true) };
    if (left <= 0) return setNotice({ type, text: `${partly}${who}: ${label}. The email is going out now.` });
    setNotice(mails // not "will be emailed": some people turned these emails off
      ? { type, until: Date.now() + left, action: undo, ids: done.map((id) => `${selectedJob.job_id}:${id}`),
          text: (s) => `${partly}${who}: ${label}. Undo within ${s} second${s === 1 ? "" : "s"} to stop the email.` }
      : { type, text: `${partly}${who}: ${label}.`, ms: failure ? 8000 : left, action: undo });
  };

  const saveNote = async (e, c) => {
    e.preventDefault();
    setSavingNote(c.resume_id);
    try {
      const { data } = await jobsAPI.saveNote(selectedJob.job_id, c.resume_id, notes[c.resume_id]);
      patchCandidate(selectedJob.job_id, c.resume_id, { note: data.note });
      setNotes(({ [c.resume_id]: _, ...rest }) => rest);
      setNotice({ type: "success", text: "Note saved." });
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't save the note. Try again.") });
    } finally {
      setSavingNote(null);
    }
  };

  const exportCsv = () => {
    const header = ["Rank", "Candidate", "File", "Match", "Status", "Years of experience", "Matched skills", "Missing skills", "Private note"];
    const rows = shownCandidates.map((c, i) => [i + 1, displayName(c), blind ? "" : c.filename, Math.round(c.similarity_score),
      STATUS_LABEL[c.status || "pending"], c.years?.has ?? "", c.matched_skills.map(skillName).join("; "), c.missing_skills.map(skillName).join("; "), c.note || ""]);
    download("\ufeff" + [header, ...rows].map((r) => r.map(csvCell).join(",")).join("\r\n"),  // the BOM makes Excel read UTF-8
      `${selectedJob.title.replace(/[^\w-]+/g, "-")}-applicants.csv`, "text/csv;charset=utf-8");
  };

  // One request at a time, as for a bulk status change.
  const sendToGroup = async (e) => {
    e.preventDefault();
    const sent = [];
    let failure = null;
    setChanging(true);
    for (const c of reachable) {
      try {
        await jobsAPI.messageCandidate(selectedJob.job_id, c.resume_id, groupMessage);
        sent.push(c.resume_id);
        patchCandidate(selectedJob.job_id, c.resume_id, { messages: c.messages + 1 });
      } catch (error) {
        failure = failure || errorMessage(error, "Couldn't send the message. Try again in a moment.");
      }
    }
    setChanging(false);
    setSelected((list) => list.filter((id) => !sent.includes(id))); // those still ticked did not get it
    if (!failure) setGroupMessage(null);
    setNotice(failure ? { type: "error", text: `Sent to ${sent.length} of ${reachable.length}. ${failure}` }
      : { type: "success", text: `Message sent to ${sent.length} candidate${sent.length === 1 ? "" : "s"}, each on their own.` });
  };

  const setClosed = async (job, closed) => {
    setSaving(true);
    try {
      await jobsAPI.setClosed(job.job_id, closed);
      await fetchJobs();
      setNotice({ type: "success", text: closed ? `${job.title} is closed. Nobody new can apply; its applicants, notes and messages stay.` : `${job.title} is open again.` });
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't change this job. Try again.") });
    } finally {
      setSaving(false);
    }
  };

  const toggleMust = async (skill) => {
    const must = selectedJob.must_have_skills;
    setSaving(true);
    try {
      await jobsAPI.update(selectedJob.job_id, { must_have_skills: must.includes(skill) ? must.filter((s) => s !== skill) : [...must, skill] });
      await fetchJobs();
      fetchCandidates(selectedJob.job_id); // every score follows it
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't save that. Try again.") });
    } finally {
      setSaving(false);
    }
  };

  const handleCreateJob = async (e) => {
    e.preventDefault();
    setSaving(true);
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
      setSaving(false);
    }
  };

  const handleEditJobClick = (job) => {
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
    setSaving(true);
    try {
      await jobsAPI.update(editingJobId, editJobForm);
      setShowEditJob(false);
      setEditingJobId(null);
      fetchJobs();
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't save your changes. Fill in the title, company and description, then try again.") });
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteJob = async (job) => {
    if (!window.confirm(`Delete ${job.title} for good? Its applicant list, notes, messages and the CVs you added go with it.${
      job.closed_at ? "" : " To only stop new applications, close the job instead."}`)) return;
    setSaving(true);
    try {
      await jobsAPI.delete(job.job_id);
      if (selectedId === job.job_id) { setSelectedId(null); setCandidates([]); openJobId.current = null; }
      fetchJobs();
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't delete this job. Try again.") });
    } finally {
      setSaving(false);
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
    
    const jobId = selectedJob.job_id;
    setUploading(true);
    // One file per request: a batch of scanned CVs takes minutes, and one long request times out at the proxy
    // while the server still saves them, so a retry would add every CV twice.
    let saved = 0;
    let firstError = null;
    for (const file of Array.from(files)) {
      if (file.size > MAX_PDF_BYTES) { firstError = firstError || `${file.name} is over 10 MB.`; continue; }
      try {
        const { data } = await jobsAPI.uploadCandidates(jobId, [file]);
        saved += data.inserted_ids.length; // 0 when the file was not a PDF
      } catch (error) {
        firstError = firstError || errorMessage(error, `Couldn't upload ${file.name}.`);
      }
    }
    await fetchCandidates(jobId);
    const skipped = files.length - saved;
    setNotice(saved === files.length
      ? { type: "success", text: `Uploaded and analysed ${saved} resume${saved === 1 ? "" : "s"}.` }
      : { type: saved ? "success" : "error", text: `Uploaded ${saved} of ${files.length} resumes. ${firstError || `${skipped} ${skipped === 1 ? "was not a PDF" : "were not PDFs"}.`}` });
    setUploading(false);
    setCvConsent(false); // it was given for these people, not for the next ones
    e.target.value = null; // Reset input
  };

  // how a match score was made, so a ranking that the skills column alone can't explain still makes sense
  const scoreWhy = (p, score) => {
    // a job that names no technical skill we know is scored on the text alone
    const bits = p.skills == null ? [`Resume fits the description ${p.fit} of 100 (the job names no skill we know)`]
      : [`Skills ${p.skills} of 60`, `Resume fits the description ${p.fit} of 40`];
    if (p.title) bits.push(`Job title word in summary +${p.title}`);
    if (p.level) bits.push(`Same seniority +${p.level}`);
    if (p.years) bits.push(`Fewer years than asked −${Math.abs(p.years)}`);
    const sum = (p.skills || 0) + p.fit + p.title + p.level + (p.years || 0);
    const note = p.skills === 0 ? " (cut to 30% because no skills match)" : sum > score + 1 ? " (capped: no 100 while skills are missing)" : "";
    return `Score ${score} = ${bits.join(" · ")}${note}`;
  };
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
  const mustHave = selectedJob?.must_have_skills || [];
  const shownCandidates = candidates.filter((c) => {
    const status = c.status || "pending";
    return (statusFilter === "all" ? status !== "rejected" : status === statusFilter)
      && (!minScore || Math.round(c.similarity_score) >= Number(minScore)) // the number on the board
      && (!onlyMust || !mustHave.some((s) => c.missing_skills.includes(s)))
      && (!skillQuery || [...c.skills, ...c.matched_skills].some((s) => s.includes(skillQuery) || skillName(s).toLowerCase().includes(skillQuery)));
  });
  const countAt = (status) => candidates.filter((c) => (c.status || "pending") === status).length;
  const longWaits = candidates.filter((c) => (c.status || "pending") === "pending" && daysSince(c.applied_at || c.status_at) >= WAIT_DAYS).length;
  const active = candidates.filter((c) => c.status !== "rejected"); // counted as on Job postings
  const average = active.length ? Math.round(active.reduce((sum, c) => sum + c.similarity_score, 0) / active.length) : null;
  const picked = shownCandidates.filter((c) => selected.includes(c.resume_id));
  const reachable = picked.filter((c) => c.user_id !== "recruiter_upload"); // the others have no account to read a message
  // Leaves out those already there, and never moves an accepted person back to shortlisted.
  const pickAll = (status) => {
    const change = picked.filter((c) => (c.status || "pending") !== status && !(status === "shortlisted" && c.status === "accepted"));
    if (!change.length) return setNotice({ type: "success", text: `Nothing to change: they are already ${status === "shortlisted" ? "shortlisted or accepted" : status}.` });
    changeStatus(Object.fromEntries(change.map((c) => [c.resume_id, status])));
  };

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
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? busyLabel : <><Icon size={16} aria-hidden="true" />{submitLabel}</>}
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
              <p>{jobList === null ? "— open · — applicants." : `${jobs.filter((j) => !j.closed_at).length} open · ${totalApplicants} applicant${totalApplicants === 1 ? "" : "s"}.`} Open a posting to see its applicants ranked.</p>
            </div>
            <div className="cc-actions">
              <button type="button" className="btn btn-primary" disabled={approved === false} onClick={() => setShowCreateJob(true)}><Plus size={16} aria-hidden="true" />Post a job</button>
            </div>
          </div>

          {approved === false && (
            <section className="cc-panel" role="status" style={{ marginBottom: 20 }}>
              <h2>Your account is waiting for approval</h2>
              <p className="cc-muted cc-flush">We check every recruiter by hand, so nobody can sign up just to collect CVs. Until then you can't post jobs or see applicants. Look in again later.</p>
            </section>
          )}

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
                  {jobs.length === 0 && <tr className="empty"><td colSpan={6}>{loadFailed ? "Couldn't load your postings. Refresh to try again." : jobList === null ? "Loading your postings…" : approved === false ? "No postings yet." : "No postings yet. Press Post a job to add your first role."}</td></tr>}
                  {jobs.map((job) => (
                    <tr key={job.job_id} className={selectedJob?.job_id === job.job_id ? "row-open" : undefined}>
                      <td className={`opt ${isToday(job.created_at) ? "amber" : "dim"}`}>
                        {isToday(job.created_at) ? <><span className="lamp" aria-hidden="true" />New</> : fmtDay(job.created_at)}
                      </td>
                      <td className="wrap">
                        <button type="button" className="rowlink" onClick={() => openJob(job)} aria-label={`${job.title} at ${job.company}: open ranked applicants`}>
                          <span className="main">{job.title}</span><span className="sub">{job.company}{job.experience_required ? ` · ${job.experience_required}` : ""}</span>
                          {job.closed_at && <span className="sub amber">Closed on {fmtDay(job.closed_at)}: no new applications</span>}
                          {job.live === false && <span className="sub amber">Hidden from candidates until your account is approved</span>}
                          {job.unread > 0 && <span className="sub amber">{job.unread} new {job.unread === 1 ? "reply" : "replies"}</span>}
                        </button>
                      </td>
                      <td className="opt wrap dim" style={{ maxWidth: 200 }}>{job.location || "—"}</td>
                      <td className="opt dim">{job.job_type}</td>
                      <td className="num"><Flap value={job.candidates_count || 0} /></td>
                      <td className="acts">
                        <button type="button" className="bbtn" onClick={() => handleEditJobClick(job)} aria-label={`Edit ${job.title}`}><Edit size={14} aria-hidden="true" /><span className="lbl">Edit</span></button>
                        <button type="button" className="bbtn" disabled={saving} onClick={() => setClosed(job, !job.closed_at)} aria-label={`${job.closed_at ? "Reopen" : "Close"} ${job.title}`}>{job.closed_at ? <Unlock size={14} aria-hidden="true" /> : <Lock size={14} aria-hidden="true" />}<span className="lbl">{job.closed_at ? "Reopen" : "Close"}</span></button>
                        <button type="button" className="bbtn warn" disabled={saving} onClick={() => handleDeleteJob(job)} aria-label={`Delete ${job.title}`}><Trash2 size={14} aria-hidden="true" /><span className="lbl">Delete</span></button>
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
                <p>{selectedJob.company}{selectedJob.location ? ` · ${selectedJob.location}` : ""} · {active.length} applicant{active.length === 1 ? "" : "s"}{average !== null ? ` · average match ${average}` : ""}{selectedJob.closed_at ? " · closed" : ""}</p>
              </div>
              <div className="cc-actions">
                {/* these CVs belong to people without an account here, so the recruiter confirms they agreed */}
                <label className="cc-consent"><input type="checkbox" checked={cvConsent} onChange={(e) => setCvConsent(e.target.checked)} />
                  These people agreed to share their CVs with me. PDFs up to 10 MB each.</label>
                <input type="file" id="batch-upload" multiple accept=".pdf" onChange={handleBatchUpload} className="sr-only" disabled={uploading || !cvConsent} />
                <label htmlFor="batch-upload" className="btn btn-secondary" aria-disabled={uploading || !cvConsent} style={{ cursor: uploading || !cvConsent ? "not-allowed" : "pointer", opacity: cvConsent && !uploading ? 1 : 0.5 }}><Upload size={16} aria-hidden="true" />{uploading ? "Reading resumes…" : "Add resumes (PDF)"}</label>
              </div>
            </div>

            {selectedJob.required_skills.length > 0 && (
              <section className="cc-must" aria-labelledby="must-h">
                <h2 id="must-h">Must-have skills</h2>
                <p className="cc-note">Press the skills this job cannot do without. They count double in the score, and candidates see which they are.</p>
                <div className="cc-chips">
                  {selectedJob.required_skills.map((s) => (
                    <button key={s} type="button" className="ltag" aria-pressed={mustHave.includes(s)} disabled={saving} onClick={() => toggleMust(s)}>{skillName(s)}</button>
                  ))}
                </div>
              </section>
            )}

            <div className="cc-toolbar">
              <div className="cc-seg" role="group" aria-label="Show status">
                {[["all", "All active"], ...Object.entries(STATUS_LABEL)].map(([id, label]) => (
                  <button key={id} type="button" aria-pressed={statusFilter === id} onClick={() => setStatusFilter(id)}>
                    {label}<em>{id === "all" ? active.length : countAt(id)}</em>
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
              {mustHave.length > 0 && <label className="cc-consent"><input type="checkbox" checked={onlyMust} onChange={(e) => setOnlyMust(e.target.checked)} />
                Only people with every must-have skill.</label>}
              <label className="cc-consent"><input type="checkbox" checked={blind} onChange={(e) => setBlind(e.target.checked)} />
                Hide names and file names while ranking. The CV still shows them.</label>
              <button type="button" className="btn btn-secondary" onClick={exportCsv} disabled={!shownCandidates.length}>
                <Download size={16} aria-hidden="true" />Export CSV</button>
            </div>
            <p className="cc-note" style={{ marginBottom: 12 }}>Shortlist, Accept and Reject email the candidate after 30 seconds, unless they turned these emails off. Until then a mis-click can be undone.</p>
            {picked.length > 0 && (
              <div className="cc-toolbar cc-bulk" role="group" aria-label="Change the selected candidates">
                <b>{picked.length} selected</b>
                <button type="button" className="btn btn-secondary btn-sm" disabled={changing} onClick={() => pickAll("shortlisted")}><Award size={14} aria-hidden="true" />Shortlist</button>
                <button type="button" className="btn btn-secondary btn-sm" disabled={changing} onClick={() => pickAll("rejected")}><X size={14} aria-hidden="true" />Reject</button>
                {reachable.length > 0 && <button type="button" className="btn btn-secondary btn-sm" disabled={changing} aria-expanded={groupMessage !== null} onClick={() => setGroupMessage(groupMessage === null ? "" : null)}><Mail size={14} aria-hidden="true" />Message</button>}
                <button type="button" className="btn btn-ghost btn-sm" disabled={changing} onClick={() => setSelected([])}>Clear</button>
                {changing && <span className="cc-note">Updating…</span>}
              </div>
            )}
            {reachable.length > 0 && groupMessage !== null && (
              <form className="cc-panel cc-groupmsg" onSubmit={sendToGroup}>
                <label className="form-label" htmlFor="group-msg">Message to {reachable.length} candidate{reachable.length === 1 ? "" : "s"}</label>
                <textarea id="group-msg" className="form-textarea" rows={4} maxLength={2000} required autoFocus disabled={changing}
                  value={groupMessage} onChange={(e) => setGroupMessage(e.target.value)} />
                <p className="cc-note">Each gets their own copy by email and can answer you here. Nobody sees who else got it.{" "}
                  {reachable.length < picked.length && "CVs you added yourself are left out: they have no account. "}{groupMessage.length}/2000</p>
                <button type="submit" className="btn btn-primary btn-sm" disabled={changing || !groupMessage.trim()}>{changing ? "Sending…" : "Send"}</button>
              </form>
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
                      const noteText = notes[key] ?? (c.note || "");
                      const actions = (
                        <>
                          {c.user_id !== "recruiter_upload" && <button type="button" className="bbtn" onClick={() => { setOpenRow(key); setDrafts((d) => ({ [key]: "", ...d })); }} aria-label={`Message ${who}`}><Mail size={14} aria-hidden="true" /><span className="lbl">Message</span></button>}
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
                                {c.unread > 0 && <span className="sub amber">{c.unread} new {c.unread === 1 ? "reply" : "replies"}</span>}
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
                              {c.years && <p>{yearsText(c.years, "this CV")}</p>}
                              <p>{c.matched_skills.map((s) => <span key={s} className="btag have">{skillName(s)}{mustHave.includes(s) && " (must-have)"}</span>)}</p>
                              {c.missing_skills.length > 0 && <p>{c.missing_skills.map((s) => <span key={s} className="btag need">{skillName(s)}{mustHave.includes(s) && " (must-have)"}</span>)}</p>}
                              <p className="phone-acts">{actions}</p>
                              {status !== "pending" && <p><button type="button" className="bbtn" disabled={changing} onClick={() => changeStatus({ [key]: "pending" })}><Undo2 size={14} aria-hidden="true" />Back to pending</button></p>}
                              {c.user_id === "recruiter_upload" && <p><button type="button" className="bbtn warn" onClick={() => removeCv(c)}><Trash2 size={14} aria-hidden="true" /><span className="lbl">Delete this CV</span></button></p>}
                              <form className="compose" onSubmit={(e) => saveNote(e, c)}>
                                <label htmlFor={`note-${key}`}>Private note</label>
                                <textarea id={`note-${key}`} rows={2} maxLength={2000} disabled={savingNote === key}
                                  value={noteText} onChange={(e) => setNotes({ ...notes, [key]: e.target.value })} />
                                <p className="cc-note">Only you see this, never the candidate. It's deleted with the job.</p>
                                <p><button type="submit" className="bbtn" disabled={savingNote !== null || noteText === (c.note || "")}>
                                  <span className="lbl">{savingNote === key ? "Saving…" : "Save note"}</span></button></p>
                              </form>
                              {(c.messages > 0 || drafts[key] !== undefined) && (
                                <Messages side="recruiter" other={who} draft={drafts[key] || ""} setDraft={(text) => setDrafts((d) => ({ ...d, [key]: text }))}
                                  load={() => jobsAPI.getMessages(selectedId, key)} send={(text) => jobsAPI.messageCandidate(selectedId, key, text)}
                                  note="We email it to them, without your address. They answer here on IntelliHire."
                                  onRead={() => patchCandidate(selectedId, key, { unread: 0 })} onNotice={setNotice}
                                  onSent={(m) => {
                                    patchCandidate(selectedId, key, { messages: c.messages + 1 });
                                    setNotice(m.emailed ? { type: "success", text: `Message sent to ${who}.` }
                                      : { type: "error", text: `${who} sees your message on IntelliHire, but the email about it could not be sent.` });
                                  }} />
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
