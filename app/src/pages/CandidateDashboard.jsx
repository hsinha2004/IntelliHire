import React, { useState, useEffect, useMemo, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { Upload, CheckCircle2, AlertCircle, Briefcase, X, ChevronRight, RefreshCw, Globe, ExternalLink, Trash2, BookmarkPlus } from "lucide-react";
import { resumeAPI, getLiveJobs, applicationsAPI, learningAPI, accountAPI, errorMessage, MAX_PDF_BYTES } from "../services/api";
import ApplicationTracker, { EMPTY_FORM, closedText, confirmWithdraw } from "../components/ApplicationTracker";
import LearningPlan from "../components/LearningPlan";
import ResumeFeedback from "../components/ResumeFeedback";
import { Notice } from "../components/Notice";
import { DashShell, Flap, scoreTone } from "../components/Concourse";
import { GROUP_ORDER, skillGroup, skillName } from "../lib/skills";
import { asUtc } from "../lib/dates";
import { yearsText } from "../lib/years";

// A cut through an emoji would leave half of it, which the API refuses.
const cut = (text, max) => text.slice(0, max).replace(/[\uD800-\uDBFF]$/, "");
// A job from the boards, within the tracker's length limits.
const trackerJob = (job) => ({
  title: cut(job.title, 200), company: cut(job.company || "Unknown", 200), description: cut(job.description || "", 20000),
  url: job.url || null, location: job.location || null, source: job.source || "live",
});

const CandidateDashboard = () => {
  const [user, setUser] = useState(null);
  const [notice, setNotice] = useState(null);
  const [tracked, setTracked] = useState({}); // live job url -> its stage in the tracker
  const [analysis, setAnalysis] = useState(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState(null);
  const [recs, setRecommendations] = useState(null); // null while loading, so the board never says "no matches" too early
  const recommendations = recs || [];
  const [activeTab, setActiveTab] = useState(() => (window.location.hash === "#tracker" ? "tracker" : "overview")); // emails link to #tracker
  const [isDragging, setIsDragging] = useState(false);
  const [targetJobDescription, setTargetJobDescription] = useState("");
  const [isAnalyzingGaps, setIsAnalyzingGaps] = useState(false);
  const [jobGaps, setJobGaps] = useState(null); // { missing_skills, asked } for a pasted job; null until checked
  const [applying, setApplying] = useState(null); // the job whose Apply or Withdraw button is resting
  const [liveJobs, setLiveJobs] = useState([]);
  const [isFetchingLiveJobs, setIsFetchingLiveJobs] = useState(false);
  const [liveJobsLocation, setLiveJobsLocation] = useState(null); // the country chosen last time; null until it is known
  const [liveJobsCached, setLiveJobsCached] = useState(false);
  const [liveJobsSources, setLiveJobsSources] = useState([]);
  const [hasSearchedLiveJobs, setHasSearchedLiveJobs] = useState(false);
  const [liveJobsError, setLiveJobsError] = useState(null);
  const [resumesList, setResumesList] = useState([]);
  const [isDeleting, setIsDeleting] = useState(null);
  const [openRow, setOpenRow] = useState(null);
  const [ownJob, setOwnJob] = useState(EMPTY_FORM); // typed for the tracker's "Add job": kept while looking at other tabs
  const [learnNext, setLearnNext] = useState(null); // same list as the Learn tab, so the button leads where the chips say
  const [apps, setApps] = useState(null); // tracker entries for the overview summary
  const [loadFailed, setLoadFailed] = useState(false); // so a failed load never reads as "no matches"
  const [scoreMove, setScoreMove] = useState(null); // how the last upload moved each tracked job's score
  const [feedback, setFeedback] = useState(null); // the AI review and the resume it is about
  const [githubName, setGithubName] = useState("");
  const [githubBusy, setGithubBusy] = useState(false);
  const navigate = useNavigate();
  // What is on screen now, for answers that arrive later: one about a resume no longer in use is dropped.
  const now = useRef({});
  now.current = { tab: activeTab, resume: analysis?.resume_id };
  const lastLoad = useRef(0);

  const groupedSkills = useMemo(() => {
    const groups = Object.fromEntries(GROUP_ORDER.map((g) => [g, []]));
    (analysis?.skills || []).forEach((skill) => groups[skillGroup(skill)].push(skill));
    return Object.fromEntries(Object.entries(groups).filter(([, skills]) => skills.length > 0));
  }, [analysis?.skills]);

  const fetchLiveJobs = async (refresh = false) => {
    const resume = analysis?.resume_id;
    if (!resume) return;
    
    setIsFetchingLiveJobs(true);
    setLiveJobsError(null);
    setHasSearchedLiveJobs(true);
    
    try {
      const response = await getLiveJobs(resume, liveJobsLocation, 30, refresh);
      if (now.current.resume !== resume) return;
      setLiveJobs(response.data.jobs || []);
      setLiveJobsCached(response.data.cached || false);
      setLiveJobsSources(response.data.sources_used || []);
    } catch (error) {
      if (now.current.resume !== resume) return;
      console.error("Error fetching live jobs:", error);
      setLiveJobsError(errorMessage(error, "Could not fetch jobs right now. Try again."));
    } finally {
      if (now.current.resume === resume) setIsFetchingLiveJobs(false);
    }
  };

  useEffect(() => {
    accountAPI.get().then((res) => setLiveJobsLocation(res.data.market), () => setLiveJobsLocation("in"));
  }, []);

  useEffect(() => {
    // results belong to one resume: a new active resume starts over
    setLiveJobs([]); setHasSearchedLiveJobs(false); setLiveJobsError(null); setJobGaps(null); setIsFetchingLiveJobs(false);
  }, [analysis?.resume_id]);

  useEffect(() => {
    if (activeTab === "jobs" && analysis?.resume_id && liveJobsLocation && !hasSearchedLiveJobs) fetchLiveJobs();
  }, [activeTab, analysis?.resume_id, hasSearchedLiveJobs, liveJobsLocation]);

  useEffect(() => {
    if (activeTab !== "jobs") return;
    applicationsAPI.list().then( // on each visit: a job may have been removed from the tracker
      (res) => setTracked(Object.fromEntries(res.data.filter((a) => a.url).map((a) => [a.url, a.status]))),
      () => {}, // the rows still work without the labels
    );
  }, [activeTab]);

  useEffect(() => {
    // refetched on each visit: tracking a job or marking a skill learned changes it
    if (activeTab !== "overview" || !analysis?.resume_id) return;
    learningAPI.get().then((res) => setLearnNext(res.data), () => setLearnNext("error"));
    applicationsAPI.list().then((res) => setApps(res.data), () => setApps("error"));
  }, [activeTab, analysis?.resume_id]);

  useEffect(() => {
    const userData = localStorage.getItem("user");
    if (!userData) {
      navigate("/login");
      return;
    }
    setUser(JSON.parse(userData));
    fetchDashboardData();
  }, [navigate]);

  const fetchDashboardData = async () => {
    const load = ++lastLoad.current;
    const old = () => load !== lastLoad.current; // another load started meanwhile, and its answers are newer
    try {
      const userData = JSON.parse(localStorage.getItem("user"));
      const { data: resumes } = await resumeAPI.getUserResumes(userData.id);
      if (old()) return resumes;
      setLoadFailed(false);
      setResumesList(resumes);

      const active = resumes.find((r) => r.active);
      if (active) {
        const analysisResponse = await resumeAPI.getById(active.resume_id);
        if (old()) return resumes;
        setAnalysis(analysisResponse.data);
        const recResponse = await resumeAPI.getRecommendations(active.resume_id);
        if (old()) return resumes;
        setRecommendations(recResponse.data.recommendations || []);
      } else {
        setAnalysis(null);
        setRecommendations([]);
      }
      return resumes;
    } catch (error) {
      if (old()) return;
      setLoadFailed(true);
      setNotice({ type: "error", text: errorMessage(error, "Couldn't load your dashboard. Check your connection and refresh.") });
    }
  };

  // Tracker scores and the Learn tab follow the resume in use; the reply says how each score moved.
  const rescoreTracked = () => {
    setScoreMove(null);
    applicationsAPI.rescore().then((res) => setScoreMove(res.data.changes), () => {});
  };

  const switchResume = async (r) => {
    setIsDeleting(r.resume_id);
    try {
      await resumeAPI.use(r.resume_id);
      await fetchDashboardData();
      rescoreTracked();
      setNotice({ type: "success", text: `Your scores now use ${r.filename}. Jobs you applied to here keep the resume you sent.` });
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't switch to that resume. Try again.") });
    } finally {
      setIsDeleting(null);
    }
  };

  const handleDeleteResume = async (resumeId) => {
    if (!window.confirm("Are you sure you want to delete this resume?")) return;
    
    setIsDeleting(resumeId);
    try {
      await resumeAPI.delete(resumeId);
      // Wait for the reload, so the page never sits empty while another resume is still there.
      const left = await fetchDashboardData();
      if (!left?.length) setActiveTab("upload");
      if (analysis?.resume_id === resumeId) {
        setScoreMove(null); // it was about the deleted one
        applicationsAPI.rescore().catch(() => {}); // tracker scores follow the resume now in use, as after an upload
      }
    } catch (error) {
      console.error("Error deleting resume:", error);
      setNotice({ type: "error", text: errorMessage(error, "Couldn't delete the resume. Check your connection and try again.") });
    } finally {
      setIsDeleting(null);
    }
  };

  const handleFileUpload = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = ""; // so choosing the same file again after an error counts as a change
    if (!file || !user) return;

    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setUploadError("Please upload a PDF file");
      return;
    }
    if (file.size > MAX_PDF_BYTES) {
      setUploadError(`${file.name} is over 10 MB. Save a smaller version and upload that.`);
      return;
    }

    setIsUploading(true);
    setUploadError(null);

    try {
      const response = await resumeAPI.upload(file);
      setAnalysis(response.data);
      fetchDashboardData(); // profile, resume list and job matches for the new resume
      rescoreTracked();
      // someone who went on to another tab stays there, with whatever they are typing
      if (now.current.tab === "upload") setActiveTab("skills");
      else setNotice({ type: "success", text: `${file.name} is read: ${response.data.skills.length} skills found.` });
    } catch (error) {
      console.error("Upload error:", error);
      const text = errorMessage(error, "Error uploading resume. Please try again.");
      setUploadError(text);
      if (now.current.tab !== "upload") setNotice({ type: "error", text });
    } finally {
      setIsUploading(false);
    }
  };

  // Withdraw takes the place of Apply: it rests a moment longer, or the second half of a double-click would press it.
  const restButton = () => setTimeout(() => setApplying(null), 1000);

  const handleApplyToJob = async (jobId) => {
    if (!analysis?.resume_id) return;
    setApplying(jobId);
    try {
      const { data } = await resumeAPI.applyToJob(analysis.resume_id, jobId);
      setResumesList((list) => list.map(r => r.resume_id === analysis.resume_id ? {
        ...r, applied_jobs: [...(r.applied_jobs || []), jobId], application_status: { ...r.application_status, [jobId]: data.status },
      } : r));
      reloadMatches(); // it now shows the score the recruiter sees, without skills only marked as learned
      setNotice({ type: "success", text: "Applied. It's in your tracker, and its status updates when the recruiter decides." });
    } catch (error) {
      console.error("Error applying to job:", error);
      setNotice({ type: "error", text: errorMessage(error, "Couldn't submit your application. Try again in a moment.") });
    } finally {
      restButton();
    }
  };

  // The server withdraws it from whichever resume applied.
  const forgetApplication = (jobId) => {
    setResumesList((list) => list.map((r) => ({ ...r, applied_jobs: (r.applied_jobs || []).filter((id) => id !== jobId) })));
    setRecommendations((list) => list && list.filter((j) => j.job_id !== jobId || !j.closed)); // a closed job is only listed for its applicants
  };

  const handleWithdrawFromJob = async (jobId, status, closed) => {
    if (!analysis?.resume_id) return;
    if (!confirmWithdraw(status, closed)) return;
    setApplying(jobId);
    try {
      await resumeAPI.withdrawFromJob(analysis.resume_id, jobId);
      forgetApplication(jobId);
    } catch (error) {
      console.error("Error withdrawing from job:", error);
      setNotice({ type: "error", text: errorMessage(error, "Couldn't withdraw your application. Try again in a moment.") });
    } finally {
      restButton();
    }
  };

  const handleAnalyzeJobGaps = async () => {
    if (!targetJobDescription.trim() || !analysis?.resume_id) return;
    setIsAnalyzingGaps(true);
    const resume = analysis.resume_id;
    try {
      const response = await resumeAPI.getSkillGaps(resume, targetJobDescription);
      if (now.current.resume === resume) setJobGaps(response.data);
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't check this job right now. Try again.") });
    } finally {
      setIsAnalyzingGaps(false);
    }
  };

  const saveToTracker = async (job) => {
    const mark = (stage) => job.url && setTracked((t) => ({ ...t, [job.url]: stage }));
    mark("saved"); // straight away, so a double-click has no second button to press
    try {
      await applicationsAPI.create(trackerJob(job));
      setNotice({ type: "success", text: `Saved "${job.title}" to your tracker` });
    } catch (error) {
      if (error.response?.status === 409) return setNotice({ type: "success", text: `"${job.title}" is already in your tracker` });
      mark(undefined);
      setNotice({ type: "error", text: errorMessage(error, "Couldn't save this job. Try again in a moment.") });
    }
  };

  // Apply opens the job board in a new tab; the tracker records the job as Applied (a saved one moves up).
  const applyLive = async (job) => {
    if (tracked[job.url] && tracked[job.url] !== "saved") return;
    try {
      const res = await applicationsAPI.create({ ...trackerJob(job), status: "applied" });
      setTracked((t) => ({ ...t, [job.url]: res.data.status }));
      setNotice({ type: "success", text: `Marked "${job.title}" as applied in your tracker` });
    } catch (error) {
      if (error.response?.status !== 409) { // 409: already in the tracker past Saved, nothing to change
        setNotice({ type: "error", text: errorMessage(error, "The job board opened, but we couldn't add it to your tracker.") });
      }
    }
  };

  const reloadMatches = () => {
    const resume = analysis?.resume_id;
    resumeAPI.getRecommendations(resume).then(
      (res) => { if (now.current.resume === resume) setRecommendations(res.data.recommendations || []); }, () => {});
  };

  // Marking a skill learned changes the scores on Overview and Jobs too.
  const onLearned = () => {
    setHasSearchedLiveJobs(false);
    reloadMatches();
  };

  const linkGithub = async (username) => {
    setGithubBusy(true);
    try {
      await accountAPI.linkGithub(username);
      const resume = now.current.resume;
      const { data } = await resumeAPI.getById(resume); // strengths now count the repos
      if (now.current.resume === resume) setAnalysis(data);
      setGithubName("");
      setNotice({ type: "success", text: username ? "GitHub linked. Your repos now count as evidence for your skills." : "GitHub unlinked." });
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't reach GitHub. Try again in a few minutes.") });
    } finally {
      setGithubBusy(false);
    }
  };
  const github = analysis?.github;
  const githubOnly = Object.entries(github?.skills || {}).filter(([s]) => !analysis.skills?.includes(s)).sort((a, b) => b[1] - a[1]);

  // what the last upload changed, biggest moves first; a job scored for the first time has no "before"
  const moved = (scoreMove || []).map((c) => ({ ...c, delta: c.before == null ? null : Math.round(c.after) - Math.round(c.before) }));
  const compared = moved.filter((c) => c.delta !== null);
  const moveSummary = compared.length
    ? `Up on ${compared.filter((c) => c.delta > 0).length}, down on ${compared.filter((c) => c.delta < 0).length}, unchanged on ${compared.filter((c) => c.delta === 0).length} of your tracked jobs. Average change ${(() => { const a = Math.round(compared.reduce((t, c) => t + c.delta, 0) / compared.length); return a > 0 ? `+${a}` : a; })()}.`
    : "Your tracked jobs now have scores from this resume.";

  const skillStrengthData = analysis
    ? Object.entries(analysis.skill_strength || {})
        .map(([name, strength]) => ({ name, strength }))
        .sort((a, b) => b.strength - a.strength)
    : [];

  // Figures are for the active resume, like everything else on the page.
  const strengthRow = (s) => (
    <div key={s.name} className="cc-strength">
      <span className="nm">{skillName(s.name)}{github?.skills?.[s.name] ? <small>{github.skills[s.name]} on GitHub</small> : null}</span>
      <span className="track">
        <span className={`cc-bar-fill ${s.strength >= 75 ? "hi" : s.strength >= 50 ? "mid" : ""}`} style={{ width: `${s.strength}%` }} />
      </span>
      <span className="val">{Math.round(s.strength)}</span>
    </div>
  );
  const STAGES = [["saved", "Saved"], ["applied", "Applied"], ["interview", "Interview"], ["offer", "Offer"]];
  const STAGE_LABEL = { ...Object.fromEntries(STAGES), rejected: "Rejected" };
  const nextSkills = (learnNext?.skills || []).filter((s) => !s.learned).slice(0, 6).map((s) => s.skill);
  const avgStrength = skillStrengthData.length ? Math.round(skillStrengthData.reduce((a, s) => a + s.strength, 0) / skillStrengthData.length) : null;
  const firstName = (user?.name || "").split(" ")[0];
  // An application belongs to the candidate, so it counts whichever resume sent it.
  const appliedStatus = (jobId) => {
    const r = resumesList.find((r) => r.applied_jobs?.includes(jobId));
    return r ? r.application_status?.[jobId] || "pending" : null;
  };
  const STATUS_LABEL = { pending: "Applied", shortlisted: "Shortlisted", accepted: "Accepted", rejected: "Rejected" };
  const STATUS_TONE = { pending: "", shortlisted: "amber", accepted: "green", rejected: "red" };
  const toggleRow = (key) => setOpenRow(openRow === key ? null : key);

  const tabs = [
    { id: "overview", label: "Overview" },
    { id: "jobs", label: "Jobs", disabled: !analysis, why: "Upload a resume first" },
    { id: "skills", label: "Skills", disabled: !analysis, why: "Upload a resume first" },
    { id: "upload", label: "Resume" },
    { id: "tracker", label: "Tracker" },
  ];
  const openPlan = () => {
    setActiveTab("skills");
    // the tab swaps after a 0.2 s fade, so the plan exists only a moment later
    setTimeout(() => document.getElementById("plan")?.scrollIntoView({ behavior: "smooth", block: "start" }), 450);
  };

  // one row of the job-matches board, used on Overview and Job matches
  const matchRow = (job, key, withDetail) => {
    const score = Math.round(job.similarity_score || 0);
    const status = appliedStatus(job.job_id);
    const open = openRow === key;
    const closed = job.closed && <span className="sub amber">Closed: no new applications</span>;
    const tag = (s, kind) => <span key={s} className={`btag ${kind}`}>{skillName(s)}{job.must_have?.includes(s) && " (must-have)"}</span>;
    return (
      <React.Fragment key={key}>
        <tr className={open ? "row-open" : undefined}>
          <td className={`num ${scoreTone(score)}`}>
            <Flap value={score} />
          </td>
          <td className="wrap">
            {withDetail ? (
              <button type="button" className="rowlink" aria-expanded={open} onClick={() => toggleRow(key)}>
                <span className="main">{job.title}</span><span className="sub">{job.company}</span>{closed}
              </button>
            ) : (<><span className="main">{job.title}</span><span className="sub">{job.company}</span>{closed}</>)}
          </td>
          <td className="opt dim">{job.missing_skills?.length ? `${job.missing_skills.length} to learn` : job.matched_skills?.length ? "None missing" : "None listed"}</td>
          <td className={status ? STATUS_TONE[status] : "dim"}>
            {status ? <Flap value={STATUS_LABEL[status]} cells /> : "—"}
          </td>
        </tr>
        {withDetail && open && (
          <tr className="detail">
            <td colSpan={4}>
              <p><b>{[job.location, job.job_type, job.experience_required].filter(Boolean).join(" · ")}</b></p>
              {job.years && <p>{yearsText(job.years, "your resume")}</p>}
              {job.matched_skills?.length > 0 && <p>{job.matched_skills.map((s) => tag(s, "have"))}</p>}
              {job.missing_skills?.length > 0 && <p>{job.missing_skills.map((s) => tag(s, "need"))}</p>}
              <p className="jd" tabIndex={0} role="region" aria-label={`Description of ${job.title}`}>{job.description}</p>
              {status ? (
                <button type="button" className="bbtn warn" disabled={applying === job.job_id} onClick={() => handleWithdrawFromJob(job.job_id, status, job.closed)}><X size={14} aria-hidden="true" />Withdraw application</button>
              ) : (
                <button type="button" className="bbtn go" disabled={applying === job.job_id} onClick={() => handleApplyToJob(job.job_id)}><Briefcase size={14} aria-hidden="true" />Apply with this resume</button>
              )}
            </td>
          </tr>
        )}
      </React.Fragment>
    );
  };

  const matchBoard = (jobs, keyPrefix, withDetail, caption) => (
    <div className="board-frame">
      <div className="board-scroll">
        <table className="board">
          <caption>{caption}</caption>
          <thead><tr><th scope="col">Match</th><th scope="col">Role</th><th scope="col" className="opt">Gaps</th><th scope="col">Status</th></tr></thead>
          <tbody>{jobs.length ? jobs.map((job) => matchRow(job, `${keyPrefix}${job.job_id}`, withDetail)) : (
            <tr className="empty"><td colSpan={4}>
              {loadFailed ? "Couldn't load your matches. Refresh to try again."
                : recs === null ? "Loading your matches…"
                : analysis ? "No posted jobs match yet. Openings from job sites are on the Jobs tab."
                : "No matches yet. They appear here once your resume is in."}
            </td></tr>
          )}</tbody>
        </table>
      </div>
    </div>
  );

  return (
    <DashShell tabs={tabs} active={activeTab} onChange={setActiveTab} userName={user?.name}>
      {activeTab === "overview" && (
        <>
          <div className="cc-title">
            <div>
              <h1>{firstName ? `Hello, ${firstName}` : "Your board"}</h1>
              <p>{analysis ? `Matching on ${analysis.filename || "your latest resume"} · ${analysis.skills?.length || 0} skills found` : loadFailed ? "Couldn't reach IntelliHire. Refresh to try again." : "Upload your resume to fill your board."}</p>
            </div>
            <div className="cc-actions">
              <button type="button" className="btn btn-primary" onClick={() => setActiveTab("upload")}><Upload size={16} aria-hidden="true" />{analysis ? "Upload new version" : "Upload resume"}</button>
            </div>
          </div>

          {matchBoard(recommendations.slice(0, 6), "ov", false, "Best matches")}
          {recommendations.length > 6 && (
            <p className="cc-more"><button type="button" className="btn btn-ghost btn-sm" onClick={() => setActiveTab("jobs")}>All {recommendations.length} matches <ChevronRight size={14} aria-hidden="true" /></button></p>
          )}

          {!analysis && !loadFailed && (
            <section className="cc-panel cc-section cc-bare" aria-label="Getting started">
              <ol className="cc-steps">
                <li className="now"><b>Upload your resume</b>PDF, scanned or digital.</li>
                <li><b>See your skills</b>What we found and how strong each one reads.</li>
                <li><b>Get matched</b>Ranked jobs, with the skills behind every score.</li>
              </ol>
            </section>
          )}

          {analysis && (
            <div className="cc-grid-2 cc-section">
              <div className="cc-figures cc-top-align">
                <div className="cc-figure"><b><Flap value={resumesList.length} /></b><span>Resumes uploaded</span></div>
                <div className="cc-figure"><b><Flap value={analysis.skills?.length || 0} /></b><span>Skills found</span></div>
                <div className="cc-figure"><b><Flap value={avgStrength ?? "—"} /></b><span>Average strength</span></div>
                <div className="cc-figure"><b><Flap value={recs ? recs.length : "—"} /></b><span>Job matches</span></div>
              </div>
              <section className="cc-panel" aria-labelledby="next-h">
                <h2 id="next-h">Learn next</h2>
                {nextSkills.length ? (
                  <>
                    <div className="cc-chips">
                      {nextSkills.map((s) => <span key={s} className="ltag need">{skillName(s)}</span>)}
                    </div>
                    {learnNext.source === "resume" && <p className="cc-note">A guess from your CV. Track jobs to see what they really ask for.</p>}
                    <button type="button" className="btn btn-secondary btn-sm cc-after" onClick={openPlan}>Open learning plan</button>
                  </>
                ) : <p className="cc-muted cc-flush">{learnNext === "error" ? "Couldn't load this. Refresh to try again." : learnNext ? (learnNext.source === "tracker" ? "No gaps found against your tracked jobs." : "Nothing to suggest yet. Save some jobs to your tracker to see what they ask for.") : "Loading…"}</p>}
              </section>
            </div>
          )}

          {analysis && (
            <div className="cc-grid-2 cc-section">
              <section className="cc-panel" aria-labelledby="apps-h">
                <h2 id="apps-h">Your applications</h2>
                {!apps || apps === "error" ? <p className="cc-muted cc-flush">{apps ? "Couldn't load this. Refresh to try again." : "Loading…"}</p> : apps.length === 0 ? (
                  <>
                    <p className="cc-muted cc-flush">Nothing tracked yet. Save openings from the Jobs tab to follow them here.</p>
                    <button type="button" className="btn btn-secondary btn-sm cc-after" onClick={() => setActiveTab("jobs")}>Find jobs</button>
                  </>
                ) : (
                  <>
                    <div className="ov-stages">
                      {STAGES.map(([id, label]) => (
                        <div key={id}><b>{apps.filter((a) => a.status === id).length}</b><span>{label}</span></div>
                      ))}
                    </div>
                    <ul className="ov-apps">
                      {apps.slice(0, 3).map((a) => (
                        <li key={a.id}>
                          <span className={`ov-score ${scoreTone(a.match?.score)}`}>{a.match ? Math.round(a.match.score) : "—"}</span>
                          <span className="ov-app"><b>{a.title}</b><span className="cc-muted">{a.company} · {a.decision === "closed" ? closedText(a) : STAGE_LABEL[a.status] || a.status}{a.unread > 0 && <b className="ov-new"> · {a.unread} new message{a.unread === 1 ? "" : "s"}</b>}</span></span>
                        </li>
                      ))}
                    </ul>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setActiveTab("tracker")}>Open tracker</button>
                  </>
                )}
              </section>
              <section className="cc-panel" aria-labelledby="top-h">
                <h2 id="top-h">Strongest skills</h2>
                {skillStrengthData.slice(0, 5).map(strengthRow)}
                <button type="button" className="btn btn-secondary btn-sm cc-after" onClick={() => setActiveTab("skills")}>See all skills</button>
              </section>
            </div>
          )}
        </>
      )}

      {activeTab === "upload" && (
        <>
          <div className="cc-title"><div><h1>Resume</h1><p>Upload a new version any time. Your matches and tracker scores use the active one: the newest, unless you pick another below.</p></div></div>
          <label
            htmlFor="resume-input"
            className={`file-upload ${isUploading ? "uploading" : ""} ${isDragging ? "dragging" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setIsDragging(true); }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setIsDragging(false);
              if (!isUploading) handleFileUpload({ target: { files: e.dataTransfer.files } });
            }}
            
          >
            <input type="file" id="resume-input" accept=".pdf" onChange={handleFileUpload} className="sr-only" disabled={isUploading} />
            {isUploading ? <RefreshCw size={36} className="animate-spin" aria-hidden="true" /> : <Upload size={36} aria-hidden="true" />}
            <h2 className="cc-drop-h">{isUploading ? "Reading your resume…" : "Drop your PDF here, or choose a file"}</h2>
            <p className="cc-muted cc-flush">PDF up to 10 MB. Scanned resumes are read with OCR, which takes a little longer.</p>
            <p className="cc-note">AI reviews send your resume text to Google Gemini. See the <a href="/privacy" target="_blank" rel="noreferrer">Privacy Policy</a>.</p>
          </label>

          {uploadError && <div className="ltag need cc-alert" role="alert"><AlertCircle size={16} aria-hidden="true" />{uploadError}</div>}
          {analysis && !uploadError && <p className="cc-muted cc-after"><CheckCircle2 size={16} aria-hidden="true" className="cc-ok" /> Active resume: {analysis.filename || "latest upload"}, {analysis.skills?.length || 0} skills found.</p>}

          {resumesList.length > 0 && (
            <section className="cc-panel cc-section cc-bare" aria-labelledby="prev-h">
              <h2 id="prev-h" className="cc-bare-h">Your uploads</h2>
              <table className="cc-uploads">
                <thead><tr><th>File</th><th className="opt">Uploaded</th><th>Skills</th><th><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {[...resumesList].reverse().map((r) => (
                    <tr key={r.resume_id}>
                      <td className="file">
                        {r.filename}{analysis?.resume_id === r.resume_id && <span className="ltag cc-pill">Active</span>}
                      </td>
                      <td className="opt cc-muted">{r.created_at ? asUtc(r.created_at).toLocaleDateString() : "—"}</td>
                      <td className="n">{Object.keys(r.skill_strength || {}).length}</td>
                      <td className="act">
                        {analysis?.resume_id !== r.resume_id && (
                          <button type="button" className="btn btn-secondary btn-sm use" onClick={() => switchResume(r)} disabled={Boolean(isDeleting) || isUploading} aria-label={`Use ${r.filename} for my scores`}>Use this one</button>
                        )}
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => handleDeleteResume(r.resume_id)} disabled={isDeleting === r.resume_id} aria-label={`Delete ${r.filename}`}>
                          {isDeleting === r.resume_id ? <RefreshCw size={16} className="animate-spin" aria-hidden="true" /> : <Trash2 size={16} aria-hidden="true" />}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
          {analysis && <section className="cc-section"><ResumeFeedback resumeId={analysis.resume_id} jobs={recommendations} result={feedback} onResult={setFeedback} /></section>}
        </>
      )}

      {activeTab === "skills" && analysis && (
        <>
          <div className="cc-title"><div><h1>Skills</h1><p>What your resume shows, how strongly, and what's missing.</p></div></div>
          {moved.length > 0 && (
            <section className="cc-panel cc-moved" aria-labelledby="moved-h">
              <h2 id="moved-h">What this resume changed</h2>
              <p className="cc-sub">{moveSummary}</p>
              <ul className="ov-apps">
                {[...moved].sort((a, b) => Math.abs(b.delta ?? 0) - Math.abs(a.delta ?? 0)).slice(0, 5).map((c) => (
                  <li key={c.id}>
                    <span className={`ov-score ${scoreTone(c.after)}`}>{Math.round(c.after)}</span>
                    <span className="ov-app"><b>{c.title}</b><span className="cc-muted">{c.company} · {c.delta === null ? "first score" : c.delta === 0 ? "no change" : `${c.delta > 0 ? "+" : ""}${c.delta}, was ${Math.round(c.before)}`}</span></span>
                  </li>
                ))}
              </ul>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setActiveTab("tracker")}>Open tracker</button>
            </section>
          )}
          <div className="cc-grid-2">
            <section className="cc-panel" aria-labelledby="str-h">
              <h2 id="str-h">Strength</h2>
              <p className="cc-sub">How much evidence your resume gives for each skill, out of 100.</p>
              {skillStrengthData.slice(0, 12).map(strengthRow)}
            </section>
            <div className="cc-stack">
              <section className="cc-panel" aria-labelledby="gap-h">
                <h2 id="gap-h">Gaps against a job</h2>
                <label htmlFor="target-jd" className="cc-sub">Paste a job description to see which of its skills you're missing.</label>
                <div className="cc-chips">
                  <input id="target-jd" type="text" className="form-input cc-grow" placeholder="Paste the job description…" maxLength={20000} value={targetJobDescription}
                    onChange={(e) => setTargetJobDescription(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") handleAnalyzeJobGaps(); }} />
                  <button type="button" className="btn btn-primary" onClick={handleAnalyzeJobGaps} disabled={isAnalyzingGaps || !targetJobDescription.trim()}>
                    {isAnalyzingGaps ? "Checking…" : "Find gaps"}
                  </button>
                </div>
                {jobGaps && (
                  <div className="cc-after" aria-live="polite">
                    <p className="cc-sub">
                      {jobGaps.missing_skills.length ? `This job asks for ${jobGaps.missing_skills.length} skill${jobGaps.missing_skills.length === 1 ? "" : "s"} your resume doesn't show:`
                        : jobGaps.asked ? "Your resume covers every skill we found in this job."
                        : "We didn't find any skills we know in this text, so we can't compare it. Paste the full job description."}
                    </p>
                    <div className="cc-chips">
                      {jobGaps.missing_skills.map((g) => <span key={g} className="ltag need">{skillName(g)}</span>)}
                    </div>
                  </div>
                )}
              </section>
              <section className="cc-panel" aria-labelledby="gh-h">
                <h2 id="gh-h">GitHub</h2>
                {github ? (
                  <>
                    <p className="cc-sub">
                      Linked to <a href={`https://github.com/${github.username}`} target="_blank" rel="noreferrer">{github.username}</a>: {github.repos} public repo{github.repos === 1 ? "" : "s"} of your own.
                      Each repo in a skill your resume shows adds to its strength.
                    </p>
                    {githubOnly.length > 0 && (
                      <>
                        <p className="cc-sub">On GitHub but not in your resume. Add the ones you can talk about:</p>
                        <div className="cc-chips">
                          {githubOnly.map(([s, n]) => <span key={s} className="ltag need">{skillName(s)}<span className="cc-tagnum">{n}</span></span>)}
                        </div>
                      </>
                    )}
                    <button type="button" className="btn btn-ghost btn-sm cc-after" onClick={() => linkGithub("")} disabled={githubBusy}>Unlink GitHub</button>
                  </>
                ) : (
                  <form onSubmit={(e) => { e.preventDefault(); linkGithub(githubName.trim()); }}>
                    <label htmlFor="gh-user" className="cc-sub">Add your GitHub username. We read the languages and topics of your own public repos as extra evidence for your skills.</label>
                    <div className="cc-chips">
                      <input id="gh-user" type="text" className="form-input cc-grow" placeholder="username" maxLength={39} autoComplete="off"
                        value={githubName} onChange={(e) => setGithubName(e.target.value)} />
                      <button type="submit" className="btn btn-primary" disabled={githubBusy || !githubName.trim()}>{githubBusy ? "Reading…" : "Link"}</button>
                    </div>
                  </form>
                )}
              </section>
            </div>
          </div>
          <section className="cc-panel cc-section" aria-labelledby="found-h">
            <h2 id="found-h">Found in your resume</h2>
            {Object.entries(groupedSkills).map(([category, skills]) => (
              <div key={category} className="cc-group">
                <h3>{category}</h3>
                <div className="cc-chips">
                  {skills.map((skill) => (
                    <span key={skill} className="ltag">{skillName(skill)}<span className="cc-tagnum">{analysis.skill_strength?.[skill] != null ? Math.round(analysis.skill_strength[skill]) : "—"}</span></span>
                  ))}
                </div>
              </div>
            ))}
          </section>
          <section id="plan" className="cc-section cc-anchor"><LearningPlan onLearned={onLearned} onNotice={setNotice} /></section>
        </>
      )}

      {activeTab === "jobs" && (
        <>
          <div className="cc-title"><div><h1>Jobs</h1><p>Everything ranked against your resume. Open a row to read about the job and see the skills behind its score.</p></div></div>
          <h2 className="cc-h2">Posted on IntelliHire</h2>
          <p className="cc-sub">Apply here and the recruiter sees your resume and score.</p>
          {matchBoard(recommendations, "jb", true, `${recommendations.length} posted ${recommendations.length === 1 ? "job" : "jobs"}`)}

          {analysis && (
            <section className="cc-section" aria-labelledby="live-h">
              <h2 id="live-h" className="cc-h2">From job sites</h2>
              <p className="cc-sub">Openings from public job boards, searched with your strongest skills. Apply opens their site; weak matches are left out.</p>
              <div className="cc-toolbar">
                <label className="cc-field" htmlFor="live-jobs-market">Job market
                  <select id="live-jobs-market" value={liveJobsLocation || "in"} onChange={(e) => setLiveJobsLocation(e.target.value)}>
                    <option value="in">India</option>
                    <option value="us">United States</option>
                    <option value="gb">United Kingdom</option>
                    <option value="au">Australia</option>
                    <option value="ca">Canada</option>
                  </select>
                </label>
                <button type="button" className="btn btn-primary" onClick={() => fetchLiveJobs(hasSearchedLiveJobs)} disabled={isFetchingLiveJobs}>
                  {isFetchingLiveJobs ? <RefreshCw size={16} className="animate-spin" aria-hidden="true" /> : <Globe size={16} aria-hidden="true" />}
                  {isFetchingLiveJobs ? "Searching…" : hasSearchedLiveJobs ? "Search again" : "Find live jobs"}
                </button>
              </div>

              <div className="board-frame" aria-busy={isFetchingLiveJobs}>
                <div className="board-scroll">
                  <table className="board">
                    <caption>
                      {isFetchingLiveJobs ? "Searching job boards…" : liveJobs.length ? `${liveJobs.length} openings · ${liveJobsSources.join(", ")}${liveJobsCached ? " · saved from earlier" : ""}` : "Live openings"}
                    </caption>
                    <thead><tr><th scope="col">Match</th><th scope="col">Role</th><th scope="col" className="opt">Location</th><th scope="col" className="opt">Source</th><th scope="col" className="acts"><span className="sr-only">Actions</span></th></tr></thead>
                    <tbody>
                      {isFetchingLiveJobs && <tr className="empty"><td colSpan={5}><span className="lamp" aria-hidden="true" />Searching the job boards for your strongest skills. This can take up to half a minute.</td></tr>}
                      {!isFetchingLiveJobs && liveJobsError && <tr className="empty"><td colSpan={5} className="red" role="alert">{liveJobsError}</td></tr>}
                      {!isFetchingLiveJobs && !liveJobsError && !hasSearchedLiveJobs && <tr className="empty"><td colSpan={5}>Pick a job market and press Find live jobs.</td></tr>}
                      {!isFetchingLiveJobs && !liveJobsError && hasSearchedLiveJobs && liveJobs.length === 0 && <tr className="empty"><td colSpan={5}>No openings in this market matched your resume well enough. Try another market.</td></tr>}
                      {!isFetchingLiveJobs && liveJobs.map((job, idx) => {
                        const key = `lv${idx}`;
                        const open = openRow === key;
                        const score = Math.round(job.similarity_score || 0);
                        return (
                          <React.Fragment key={key}>
                            <tr className={open ? "row-open" : undefined}>
                              <td className={`num ${scoreTone(score)}`}><Flap value={score} /></td>
                              <td className="wrap">
                                <button type="button" className="rowlink" aria-expanded={open} onClick={() => toggleRow(key)}>
                                  <span className="main">{job.title}</span><span className="sub">{job.company}</span>
                                </button>
                              </td>
                              <td className="opt wrap dim loc">{job.location || "Remote"}</td>
                              <td className="opt dim">{job.source}</td>
                              <td className="acts">
                                {tracked[job.url]
                                  ? <span className="dim trk-state">{tracked[job.url] === "saved" ? "Saved" : "Applied"}</span>
                                  : <button type="button" className="bbtn" onClick={() => saveToTracker(job)} aria-label={`Save ${job.title} to tracker`}><BookmarkPlus size={14} aria-hidden="true" /><span className="lbl">Save</span></button>}
                                {job.url && <a className="bbtn go" href={job.url} target="_blank" rel="noreferrer" onClick={() => applyLive(job)} aria-label={`Apply for ${job.title} (opens the job board and marks it applied in your tracker)`}><span className="lbl">Apply</span><ExternalLink size={14} aria-hidden="true" /></a>}
                              </td>
                            </tr>
                            {open && (
                              <tr className="detail"><td colSpan={5}>
                                {job.salary && <p><b className="sal">{job.salary}</b></p>}
                                {job.description && <p>{job.description.length > 420 ? `${job.description.slice(0, 420)}…` : job.description}</p>}
                                {job.matched_skills?.length > 0 && <p>{job.matched_skills.map((s) => <span key={s} className="btag have">{skillName(s)}</span>)}</p>}
                                {job.missing_skills?.length > 0 && <p>{job.missing_skills.map((s) => <span key={s} className="btag need">{skillName(s)}</span>)}</p>}
                              </td></tr>
                            )}
                          </React.Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </section>
          )}
        </>
      )}

      {activeTab === "tracker" && <ApplicationTracker form={ownJob} setForm={setOwnJob} onNotice={setNotice} onWithdrawn={forgetApplication} />}

      <Notice notice={notice} onClose={(n) => setNotice((now) => (now === n ? null : now))} />
    </DashShell>
  );
};

export default CandidateDashboard;
