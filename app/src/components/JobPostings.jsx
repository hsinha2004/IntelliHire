import React, { useEffect, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Plus, X, Edit, Trash2, Lock, Unlock } from "lucide-react";
import { Flap } from "./Concourse";
import { jobsAPI, errorMessage } from "../services/api";
import { asUtc } from "../lib/dates";
import { keepTabInside } from "../lib/dialog";

export const EMPTY_JOB = { title: "", company: "", description: "", location: "", job_type: "full-time", experience_required: "" };

/** The recruiter's own jobs: post, edit, close, reopen and delete. jobList is null while loading. */
export default function JobPostings({ jobList, loadFailed, approved, openId, onOpen, reload, onDeleted, newJob, setNewJob, onNotice }) {
  const jobs = jobList || [];
  const [showCreateJob, setShowCreateJob] = useState(false);
  const [showEditJob, setShowEditJob] = useState(false);
  const [editingJobId, setEditingJobId] = useState(null);
  const [editJobForm, setEditJobForm] = useState(EMPTY_JOB);
  const savedJobForm = useRef(null); // the job as it was when its edit form opened
  const [saving, setSaving] = useState(false);
  const totalApplicants = jobs.reduce((acc, j) => acc + (j.candidates_count || 0), 0);
  // return focus to whatever opened a job dialog once it closes
  const modalOpener = useRef(null);
  const modalOpen = showCreateJob || showEditJob;
  // read during render: the dialog's autoFocus moves focus before any effect runs
  if (modalOpen && !modalOpener.current) modalOpener.current = document.activeElement;
  useEffect(() => {
    if (!modalOpen && modalOpener.current) { modalOpener.current.focus?.(); modalOpener.current = null; }
  }, [modalOpen]);

  const setClosed = async (job, closed) => {
    setSaving(true);
    try {
      await jobsAPI.setClosed(job.job_id, closed);
      await reload();
      onNotice({ type: "success", text: closed ? `${job.title} is closed. Nobody new can apply; its applicants, notes and messages stay.` : `${job.title} is open again.` });
    } catch (error) {
      onNotice({ type: "error", text: errorMessage(error, "Couldn't change this job. Try again.") });
    } finally {
      setSaving(false);
    }
  };

  const handleCreateJob = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      await jobsAPI.create(newJob);
      setShowCreateJob(false);
      setNewJob(EMPTY_JOB);
      reload();
    } catch (error) {
      onNotice({ type: "error", text: errorMessage(error, "Couldn't post this job. Fill in the title, company and description, then try again.") });
    } finally {
      setSaving(false);
    }
  };

  const handleEditJobClick = (job) => {
    setEditingJobId(job.job_id);
    savedJobForm.current = Object.fromEntries(Object.entries(EMPTY_JOB).map(([k, empty]) => [k, job[k] || empty]));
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
      reload();
    } catch (error) {
      onNotice({ type: "error", text: errorMessage(error, "Couldn't save your changes. Fill in the title, company and description, then try again.") });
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
      onDeleted(job.job_id);
      reload();
    } catch (error) {
      onNotice({ type: "error", text: errorMessage(error, "Couldn't delete this job. Try again.") });
    } finally {
      setSaving(false);
    }
  };

  const isToday = (d) => d && asUtc(d).toDateString() === new Date().toDateString();
  const fmtDay = (d) => (d ? asUtc(d).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "—");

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

  return (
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
                <tr key={job.job_id} className={openId === job.job_id ? "row-open" : undefined}>
                  <td className={`opt ${isToday(job.created_at) ? "amber" : "dim"}`}>
                    {isToday(job.created_at) ? <><span className="lamp" aria-hidden="true" />New</> : fmtDay(job.created_at)}
                  </td>
                  <td className="wrap">
                    <button type="button" className="rowlink" onClick={() => onOpen(job)} aria-label={`${job.title} at ${job.company}: open ranked applicants`}>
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
        {showCreateJob && jobModal({ title: "Post a job", form: newJob, setForm: setNewJob, onSubmit: handleCreateJob, onClose: () => setShowCreateJob(false), prefix: "create-job", submitLabel: "Post job", busyLabel: "Posting…", Icon: Plus })}
        {showEditJob && jobModal({ title: "Edit posting", form: editJobForm, setForm: setEditJobForm, onSubmit: submitEditJob, onClose: closeEditJob, prefix: "edit-job", submitLabel: "Save changes", busyLabel: "Saving…", Icon: Edit })}
      </AnimatePresence>
    </>
  );
}
