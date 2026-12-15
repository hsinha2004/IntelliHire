import React, { useState, useEffect, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { Upload, CheckCircle2, AlertCircle, Briefcase, X, ChevronRight, RefreshCw, Globe, ExternalLink, Trash2, BookmarkPlus } from "lucide-react";
import { resumeAPI, jobsAPI, getLiveJobs, applicationsAPI, errorMessage } from "../services/api";
import ApplicationTracker from "../components/ApplicationTracker";
import LearningPlan from "../components/LearningPlan";
import WeeklyEmailToggle from "../components/WeeklyEmailToggle";
import ResumeFeedback from "../components/ResumeFeedback";
import { Notice } from "../components/Notice";
import { DashShell, Flap, scoreTone } from "../components/Concourse";

const CandidateDashboard = () => {
  const [user, setUser] = useState(null);
  const [notice, setNotice] = useState(null);
  const [tracked, setTracked] = useState({}); // live job url -> its stage in the tracker
  const [analysis, setAnalysis] = useState(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState(null);
  const [recommendations, setRecommendations] = useState([]);
  const [skillProfile, setSkillProfile] = useState(null);
  const [activeTab, setActiveTab] = useState("overview");
  const [isDragging, setIsDragging] = useState(false);
  const [simulatedSkills, setSimulatedSkills] = useState([]);
  const [showSimulation, setShowSimulation] = useState(false);
  const [targetJobDescription, setTargetJobDescription] = useState("");
  const [isAnalyzingGaps, setIsAnalyzingGaps] = useState(false);
  const [liveJobs, setLiveJobs] = useState([]);
  const [isFetchingLiveJobs, setIsFetchingLiveJobs] = useState(false);
  const [liveJobsLocation, setLiveJobsLocation] = useState("in");
  const [liveJobsCached, setLiveJobsCached] = useState(false);
  const [liveJobsSources, setLiveJobsSources] = useState([]);
  const [hasSearchedLiveJobs, setHasSearchedLiveJobs] = useState(false);
  const [liveJobsError, setLiveJobsError] = useState(null);
  const [resumesList, setResumesList] = useState([]);
  const [isDeleting, setIsDeleting] = useState(null);
  const [openRow, setOpenRow] = useState(null);
  const navigate = useNavigate();

  const groupedSkills = useMemo(() => {
    if (!analysis?.skills) return {};
    const groups = {
      "Engineering": [],
      "Data & AI": [],
      "Infrastructure": [],
      "Core Skills": []
    };
    
    // Skill categorization logic based on the image's groupings
    const engKeywords = ["javascript", "python", "java", "c++", "c#", "html", "css", "react", "node", "angular", "typescript", "ruby", "php", "swift", "django", "flask", "spring", "vue", "android", "ios"];
    const dataKeywords = ["data", "machine", "deep", "tensorflow", "pytorch", "nlp", "pandas", "numpy", "sql", "statistics", "math", "analytics", "scikit", "tableau", "power bi", "r", "opencv"];
    const infraKeywords = ["aws", "azure", "cloud", "docker", "kubernetes", "git", "linux", "jenkins", "devops", "mongo", "postgres", "mysql", "redis", "nginx", "kafka", "elasticsearch", "cassandra", "github", "agile"];
    
    analysis.skills.forEach(skill => {
      const s = skill.toLowerCase();
      if (dataKeywords.some(k => s.includes(k))) groups["Data & AI"].push(skill);
      else if (infraKeywords.some(k => s.includes(k))) groups["Infrastructure"].push(skill);
      else if (engKeywords.some(k => s.includes(k))) groups["Engineering"].push(skill);
      else groups["Core Skills"].push(skill);
    });
    
    // Only return groups that actually have skills
    return Object.fromEntries(Object.entries(groups).filter(([_, arr]) => arr.length > 0));
  }, [analysis?.skills]);

  const fetchLiveJobs = async () => {
    if (!analysis?.resume_id) return;
    
    setIsFetchingLiveJobs(true);
    setLiveJobsError(null);
    setHasSearchedLiveJobs(true);
    
    try {
      const response = await getLiveJobs(analysis.resume_id, liveJobsLocation, 30);
      setLiveJobs(response.data.jobs || []);
      setLiveJobsCached(response.data.cached || false);
      setLiveJobsSources(response.data.sources_used || []);
      applicationsAPI.list().then(
        (res) => setTracked(Object.fromEntries(res.data.filter((a) => a.url).map((a) => [a.url, a.status]))),
        () => {}, // the rows still work without the labels
      );
    } catch (error) {
      console.error("Error fetching live jobs:", error);
      setLiveJobsError("Could not fetch jobs right now. Try again.");
    } finally {
      setIsFetchingLiveJobs(false);
    }
  };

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
    try {
      const userData = JSON.parse(localStorage.getItem("user"));
      
      // 1. Fetch overall skill profile for stats
      const profileResponse = await resumeAPI.getSkillProfile(userData.id);
      setSkillProfile(profileResponse.data);
      
      // 2. Fetch user's resumes to load the most recent one
      const resumesResponse = await resumeAPI.getUserResumes(userData.id);
      const resumes = resumesResponse.data;
      setResumesList(resumes || []);
      
      if (resumes && resumes.length > 0) {
        // Last one is typically the newest
        const latestResume = resumes[resumes.length - 1];
        
        // Get full analysis for this resume
        const analysisResponse = await resumeAPI.getById(latestResume.resume_id);
        setAnalysis(analysisResponse.data);
        
        // Fetch job recommendations
        const recResponse = await resumeAPI.getRecommendations(latestResume.resume_id);
        setRecommendations(recResponse.data.recommendations || []);
      } else {
        setAnalysis(null);
        setRecommendations([]);
      }
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't load your dashboard. Check your connection and refresh.") });
    }
  };

  const handleDeleteResume = async (resumeId) => {
    if (!window.confirm("Are you sure you want to delete this resume?")) return;
    
    setIsDeleting(resumeId);
    try {
      await resumeAPI.delete(resumeId);
      
      // If the deleted resume was the currently loaded active one
      if (analysis && analysis.resume_id === resumeId) {
        setAnalysis(null);
        setRecommendations([]);
        setActiveTab("upload");
      }
      
      // Refresh the dashboard data (this will auto-select the next most recent resume)
      fetchDashboardData();
    } catch (error) {
      console.error("Error deleting resume:", error);
      setNotice({ type: "error", text: error.response?.data?.detail || "Couldn't delete the resume. Check your connection and try again." });
    } finally {
      setIsDeleting(null);
    }
  };

  const handleFileUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file || !user) return;

    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setUploadError("Please upload a PDF file");
      return;
    }

    setIsUploading(true);
    setUploadError(null);

    try {
      const response = await resumeAPI.upload(file);
      setAnalysis(response.data);

      // Fetch job recommendations
      const recResponse = await resumeAPI.getRecommendations(
        response.data.resume_id
      );
      setRecommendations(recResponse.data.recommendations);

      // Refresh skill profile
      fetchDashboardData();

      setActiveTab("skills");
    } catch (error) {
      console.error("Upload error:", error);
      setUploadError(
        error.response?.data?.detail || "Error uploading resume. Please try again."
      );
    } finally {
      setIsUploading(false);
    }
  };

  const handleApplyToJob = async (jobId) => {
    if (!analysis?.resume_id) return;
    try {
      await resumeAPI.applyToJob(analysis.resume_id, jobId);
      setAnalysis({
        ...analysis,
        applied_jobs: [...(analysis.applied_jobs || []), jobId]
      });
      setResumesList(resumesList.map(r => 
        r.resume_id === analysis.resume_id ? { ...r, applied_jobs: [...(r.applied_jobs || []), jobId] } : r
      ));
      setNotice({ type: "success", text: "Applied. It's in your tracker, and its status updates when the recruiter decides." });
    } catch (error) {
      console.error("Error applying to job:", error);
      setNotice({ type: "error", text: error.response?.data?.detail || "Couldn't submit your application. Try again in a moment." });
    }
  };

  const handleWithdrawFromJob = async (jobId) => {
    if (!analysis?.resume_id) return;
    try {
      await resumeAPI.withdrawFromJob(analysis.resume_id, jobId);
      setAnalysis({
        ...analysis,
        applied_jobs: (analysis.applied_jobs || []).filter(id => id !== jobId)
      });
      setResumesList(resumesList.map(r => 
        r.resume_id === analysis.resume_id ? { ...r, applied_jobs: (r.applied_jobs || []).filter(id => id !== jobId) } : r
      ));
    } catch (error) {
      console.error("Error withdrawing from job:", error);
      setNotice({ type: "error", text: error.response?.data?.detail || "Couldn't withdraw your application. Try again in a moment." });
    }
  };

  const handleAnalyzeJobGaps = async () => {
    if (!targetJobDescription.trim() || !analysis?.resume_id) return;
    setIsAnalyzingGaps(true);
    try {
      const response = await resumeAPI.getSkillGaps(analysis.resume_id, targetJobDescription);
      setAnalysis(prev => ({
        ...prev,
        skill_gaps: response.data.missing_skills || []
      }));
    } catch (error) {
      setNotice({ type: "error", text: errorMessage(error, "Couldn't check this job right now. Try again.") });
    } finally {
      setIsAnalyzingGaps(false);
    }
  };

  const handleSkillSimulation = (skill) => {
    if (simulatedSkills.includes(skill)) {
      setSimulatedSkills(simulatedSkills.filter((s) => s !== skill));
    } else {
      setSimulatedSkills([...simulatedSkills, skill]);
    }
  };

  const saveToTracker = async (job) => {
    try {
      await applicationsAPI.create({
        title: job.title.slice(0, 200), company: (job.company || "Unknown").slice(0, 200),
        description: job.description || "", url: job.url || null, location: job.location || null, source: job.source || "live",
      });
      if (job.url) setTracked((t) => ({ ...t, [job.url]: "saved" }));
      setNotice({ type: "success", text: `Saved "${job.title}" to your tracker` });
    } catch (error) {
      setNotice({ type: "error", text: error.response?.data?.detail || "Couldn't save this job. Try again in a moment." });
    }
  };

  // Apply opens the job board in a new tab; the tracker records the job as Applied (a saved one moves up).
  const applyLive = async (job) => {
    if (tracked[job.url] && tracked[job.url] !== "saved") return;
    try {
      const res = await applicationsAPI.create({
        title: job.title.slice(0, 200), company: (job.company || "Unknown").slice(0, 200),
        description: job.description || "", url: job.url, location: job.location || null, source: job.source || "live",
        status: "applied",
      });
      setTracked((t) => ({ ...t, [job.url]: res.data.status }));
      setNotice({ type: "success", text: `Marked "${job.title}" as applied in your tracker` });
    } catch (error) {
      if (error.response?.status !== 409) { // 409: already in the tracker past Saved, nothing to change
        setNotice({ type: "error", text: errorMessage(error, "The job board opened, but we couldn't add it to your tracker.") });
      }
    }
  };

  const getMatchScore = (job) => {
    if (!analysis) return job.similarity_score || job.match_score || 0;
    
    // Calculate simulated score with added skills
    const baseScore = job.similarity_score || job.match_score || 0;
    const missingSkills = job.missing_skills || [];
    const missingSkillsLower = missingSkills.map(s => s.toLowerCase());
    
    const matchedSimulated = simulatedSkills.filter((s) =>
      missingSkillsLower.includes(s.toLowerCase())
    );
    
    if (missingSkills.length > 0 && matchedSimulated.length > 0) {
      const boost = (matchedSimulated.length / missingSkills.length) * 20;
      return Math.min(100, baseScore + boost);
    }
    return baseScore;
  };

  const renderSimulationBlock = () => {
    if (!analysis?.skill_gaps?.length) return null;
    return (
      <section className="cc-panel" style={{ marginBottom: 18 }} aria-labelledby="sim-h">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <div>
            <h2 id="sim-h" style={{ margin: 0 }}>What if you learned…</h2>
            <p className="cc-muted" style={{ margin: "2px 0 0", fontSize: 14 }}>Tick a missing skill to see how your match scores would move.</p>
          </div>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowSimulation(!showSimulation)} aria-expanded={showSimulation}>
            {showSimulation ? "Hide" : "Try it"}
          </button>
        </div>
        {showSimulation && (
          <div style={{ marginTop: 14, display: "flex", flexWrap: "wrap", gap: 8 }}>
            {analysis.skill_gaps.map((skill) => (
              <label key={skill} className={`ltag${simulatedSkills.includes(skill) ? " have" : ""}`} style={{ cursor: "pointer" }}>
                <input type="checkbox" checked={simulatedSkills.includes(skill)} onChange={() => handleSkillSimulation(skill)} style={{ accentColor: "var(--cc-ink)" }} />
                {skill}
              </label>
            ))}
          </div>
        )}
      </section>
    );
  };

  const skillStrengthData = analysis
    ? Object.entries(analysis.skill_strength || {})
        .map(([name, strength]) => ({ name, strength }))
        .sort((a, b) => b.strength - a.strength)
    : [];

  const strengths = Object.values(skillProfile?.skill_strengths || {});
  const avgStrength = strengths.length ? Math.round(strengths.reduce((a, b) => a + b, 0) / strengths.length) : null;
  const firstName = (user?.name || "").split(" ")[0];
  const appliedStatus = (jobId) => {
    if (!analysis?.applied_jobs?.includes(jobId)) return null;
    return analysis?.application_status?.[jobId] || "pending";
  };
  const STATUS_LABEL = { pending: "Applied", shortlisted: "Shortlisted", accepted: "Accepted", rejected: "Rejected" };
  const STATUS_TONE = { pending: "", shortlisted: "amber", accepted: "green", rejected: "red" };
  const toggleRow = (key) => setOpenRow(openRow === key ? null : key);

  const tabs = [
    { id: "overview", label: "Overview" },
    { id: "upload", label: "Resume" },
    { id: "skills", label: "Skills", disabled: !analysis, why: "Upload a resume first" },
    { id: "jobs", label: "Job matches", disabled: recommendations.length === 0, why: "No matches yet" },
    { id: "live_jobs", label: "Live jobs", disabled: !analysis, why: "Upload a resume first" },
    { id: "tracker", label: "Tracker" },
    { id: "learn", label: "Learn" },
    { id: "ai_feedback", label: "AI feedback" },
  ];

  // one row of the job-matches board, used on Overview and Job matches
  const matchRow = (job, key, withDetail) => {
    const score = Math.round(getMatchScore(job));
    const base = Math.round(job.similarity_score || job.match_score || 0);
    const status = appliedStatus(job.job_id);
    const open = openRow === key;
    return (
      <React.Fragment key={key}>
        <tr className={open ? "row-open" : undefined}>
          <td className={`num ${scoreTone(score)}`}>
            <Flap value={score} />{score !== base && <span className="sub amber">+{score - base} if learned</span>}
          </td>
          <td className="wrap">
            {withDetail ? (
              <button type="button" className="rowlink" aria-expanded={open} onClick={() => toggleRow(key)}>
                <span className="main">{job.title}</span><span className="sub">{job.company}</span>
              </button>
            ) : (<><span className="main">{job.title}</span><span className="sub">{job.company}</span></>)}
          </td>
          <td className="opt dim">{job.missing_skills?.length ? `${job.missing_skills.length} to learn` : "None missing"}</td>
          <td className={status ? STATUS_TONE[status] : "dim"}>
            {status ? <Flap value={STATUS_LABEL[status]} cells /> : "—"}
          </td>
        </tr>
        {withDetail && open && (
          <tr className="detail">
            <td colSpan={4}>
              {job.matched_skills?.length > 0 && <p>{job.matched_skills.map((s) => <span key={s} className="btag have">{s}</span>)}</p>}
              {job.missing_skills?.length > 0 && (
                <p>{job.missing_skills.map((s) => <span key={s} className={`btag ${simulatedSkills.includes(s) ? "sim" : "need"}`}>{s}</span>)}</p>
              )}
              {status ? (
                status === "pending" && <button type="button" className="bbtn warn" onClick={() => handleWithdrawFromJob(job.job_id)}><X size={14} aria-hidden="true" />Withdraw application</button>
              ) : (
                <button type="button" className="bbtn go" onClick={() => handleApplyToJob(job.job_id)}><Briefcase size={14} aria-hidden="true" />Apply with this resume</button>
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
          <tbody>{jobs.map((job, i) => matchRow(job, `${keyPrefix}${i}`, withDetail))}</tbody>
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
              <p>{analysis ? `Matching on ${analysis.filename || "your latest resume"} · ${analysis.skills?.length || 0} skills found` : "Upload your resume to fill your board."}</p>
            </div>
            <div className="cc-actions">
              <button type="button" className="btn btn-primary" onClick={() => setActiveTab("upload")}><Upload size={16} aria-hidden="true" />{analysis ? "Upload new version" : "Upload resume"}</button>
            </div>
          </div>

          {recommendations.length > 0 ? (
            <>
              {matchBoard(recommendations.slice(0, 6), "ov", false, "Best matches")}
              {recommendations.length > 6 && (
                <p style={{ margin: "10px 2px 0" }}><button type="button" className="btn btn-ghost btn-sm" onClick={() => setActiveTab("jobs")}>All {recommendations.length} matches <ChevronRight size={14} aria-hidden="true" /></button></p>
              )}
            </>
          ) : (
            <div className="board-frame"><div className="board-scroll">
              <table className="board">
                <caption>Best matches</caption>
                <thead><tr><th scope="col">Match</th><th scope="col">Role</th><th scope="col">Status</th></tr></thead>
                <tbody><tr className="empty"><td colSpan={3}>{analysis ? "No posted jobs match yet. Try Live jobs for openings from job boards." : "No departures yet. Your matches appear here once your resume is in."}</td></tr></tbody>
              </table>
            </div></div>
          )}

          {!analysis && (
            <section className="cc-panel cc-section" style={{ padding: 0 }} aria-label="Getting started">
              <ol className="cc-steps">
                <li className="now"><b>Upload your resume</b>PDF, scanned or digital.</li>
                <li><b>See your skills</b>What we found and how strong each one reads.</li>
                <li><b>Get matched</b>Ranked jobs, with the skills behind every score.</li>
              </ol>
            </section>
          )}

          {analysis && (
            <div className="cc-grid-2 cc-section">
              <div className="cc-figures" style={{ alignSelf: "start" }}>
                <div className="cc-figure"><b><Flap value={skillProfile?.total_resumes || 0} /></b><span>Resumes uploaded</span></div>
                <div className="cc-figure"><b><Flap value={skillProfile?.all_skills?.length || 0} /></b><span>Skills found</span></div>
                <div className="cc-figure"><b><Flap value={avgStrength ?? "—"} /></b><span>Average strength</span></div>
                <div className="cc-figure"><b><Flap value={recommendations.length} /></b><span>Job matches</span></div>
              </div>
              <section className="cc-panel" aria-labelledby="next-h">
                <h2 id="next-h">Learn next</h2>
                {analysis.skill_gaps?.length ? (
                  <>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                      {analysis.skill_gaps.slice(0, 6).map((s) => <span key={s} className="ltag need">{s}</span>)}
                    </div>
                    <button type="button" className="btn btn-secondary btn-sm" style={{ marginTop: 14 }} onClick={() => setActiveTab("learn")}>Open learning plan</button>
                  </>
                ) : <p className="cc-muted" style={{ margin: 0 }}>No gaps found against your matches.</p>}
              </section>
            </div>
          )}
        </>
      )}

      {activeTab === "upload" && (
        <>
          <div className="cc-title"><div><h1>Resume</h1><p>Upload a new version any time; your matches and tracker scores update from the latest one.</p></div></div>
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
            style={{ display: "block", borderRadius: "var(--radius-xl)", padding: "44px 24px" }}
          >
            <input type="file" id="resume-input" accept=".pdf" onChange={handleFileUpload} className="sr-only" disabled={isUploading} />
            {isUploading ? <RefreshCw size={36} className="animate-spin" aria-hidden="true" /> : <Upload size={36} aria-hidden="true" />}
            <h2 style={{ fontSize: 20, margin: "12px 0 4px" }}>{isUploading ? "Reading your resume…" : "Drop your PDF here, or choose a file"}</h2>
            <p className="cc-muted" style={{ margin: 0 }}>PDF up to 10 MB. Scanned resumes are read with OCR, which takes a little longer.</p>
          </label>

          {uploadError && <div className="ltag need" role="alert" style={{ marginTop: 14, padding: "10px 14px" }}><AlertCircle size={16} aria-hidden="true" />{uploadError}</div>}
          {analysis && !uploadError && <p className="cc-muted" style={{ marginTop: 14 }}><CheckCircle2 size={15} aria-hidden="true" style={{ verticalAlign: "-2px", color: "var(--cc-green-ink)" }} /> Active resume: {analysis.filename || "latest upload"}, {analysis.skills?.length || 0} skills found.</p>}

          {resumesList.length > 0 && (
            <section className="cc-panel cc-section" aria-labelledby="prev-h" style={{ padding: 0 }}>
              <h2 id="prev-h" style={{ padding: "18px 22px 6px", margin: 0 }}>Your uploads</h2>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 14.5 }}>
                <thead><tr style={{ textAlign: "left", color: "var(--cc-muted)", fontSize: 13 }}><th style={{ padding: "8px 22px" }}>File</th><th className="opt">Uploaded</th><th>Skills</th><th><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {[...resumesList].reverse().map((r) => (
                    <tr key={r.resume_id} style={{ borderTop: "1px solid var(--cc-line)" }}>
                      <td style={{ padding: "12px 22px", fontWeight: 600, color: "var(--cc-ink)" }}>
                        {r.filename}{analysis?.resume_id === r.resume_id && <span className="ltag" style={{ marginLeft: 8, fontSize: 12, padding: "2px 7px" }}>Active</span>}
                      </td>
                      <td className="opt cc-muted">{r.created_at ? new Date(r.created_at).toLocaleDateString() : "—"}</td>
                      <td style={{ fontVariantNumeric: "tabular-nums" }}>{Object.keys(r.skill_strength || {}).length}</td>
                      <td style={{ textAlign: "right", paddingRight: 14 }}>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => handleDeleteResume(r.resume_id)} disabled={isDeleting === r.resume_id} aria-label={`Delete ${r.filename}`} style={{ color: "var(--cc-red)" }}>
                          {isDeleting === r.resume_id ? <RefreshCw size={16} className="animate-spin" aria-hidden="true" /> : <Trash2 size={16} aria-hidden="true" />}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </>
      )}

      {activeTab === "skills" && analysis && (
        <>
          <div className="cc-title"><div><h1>Skills</h1><p>What your resume shows, how strongly, and what's missing.</p></div></div>
          <div className="cc-grid-2">
            <section className="cc-panel" aria-labelledby="str-h">
              <h2 id="str-h">Strength</h2>
              <p className="cc-muted" style={{ margin: "-6px 0 14px", fontSize: 14 }}>How much evidence your resume gives for each skill, out of 100.</p>
              {skillStrengthData.slice(0, 12).map((s) => (
                <div key={s.name} style={{ display: "grid", gridTemplateColumns: "minmax(110px, 180px) 1fr 40px", gap: 12, alignItems: "center", padding: "6px 0" }}>
                  <span style={{ fontWeight: 600, color: "var(--cc-ink)", textTransform: "capitalize" }}>{s.name}</span>
                  <span style={{ height: 8, background: "var(--bg-secondary)", borderRadius: 2, overflow: "hidden" }}>
                    <span className="cc-bar-fill" style={{ display: "block", height: "100%", width: `${s.strength}%`, background: s.strength >= 75 ? "var(--cc-ink)" : s.strength >= 50 ? "var(--cc-steel-dark)" : "var(--cc-steel)" }} />
                  </span>
                  <span style={{ font: "600 17px/1 var(--cc-cond)", color: "var(--cc-ink)", textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{s.strength}</span>
                </div>
              ))}
            </section>
            <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
              <section className="cc-panel" aria-labelledby="gap-h">
                <h2 id="gap-h">Gaps against a job</h2>
                <label htmlFor="target-jd" className="cc-muted" style={{ display: "block", fontSize: 14, marginBottom: 8 }}>Paste a job description to see which of its skills you're missing.</label>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <input id="target-jd" type="text" className="form-input" placeholder="Paste the job description…" value={targetJobDescription}
                    onChange={(e) => setTargetJobDescription(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") handleAnalyzeJobGaps(); }}
                    style={{ flex: "1 1 200px", width: "auto", padding: "9px 12px" }} />
                  <button type="button" className="btn btn-primary" onClick={handleAnalyzeJobGaps} disabled={isAnalyzingGaps || !targetJobDescription.trim()}>
                    {isAnalyzingGaps ? "Checking…" : "Find gaps"}
                  </button>
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 14 }}>
                  {analysis.skill_gaps?.length ? analysis.skill_gaps.map((g) => <span key={g} className="ltag need" style={{ textTransform: "capitalize" }}>{g}</span>)
                    : <span className="cc-muted" style={{ fontSize: 14 }}>No gaps found.</span>}
                </div>
              </section>
              {analysis.learning_path?.length > 0 && (
                <section className="cc-panel" aria-labelledby="path-h">
                  <h2 id="path-h">Suggested order to learn</h2>
                  <ol style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {analysis.learning_path.slice(0, 8).map((skill, i) => (
                      <li key={skill} style={{ display: "flex", alignItems: "baseline", gap: 12, padding: "7px 0", borderTop: i ? "1px solid var(--cc-line)" : "none" }}>
                        <span style={{ font: "600 18px/1 var(--cc-cond)", color: i === 0 ? "var(--cc-amber-ink)" : "var(--cc-steel-dark)", width: 24, fontVariantNumeric: "tabular-nums" }}>{String(i + 1).padStart(2, "0")}</span>
                        <span style={{ fontWeight: 600, color: "var(--cc-ink)", textTransform: "capitalize" }}>{skill}</span>
                        {i === 0 && <span className="cc-muted" style={{ fontSize: 13.5 }}>start here</span>}
                      </li>
                    ))}
                  </ol>
                </section>
              )}
            </div>
          </div>
          <section className="cc-panel cc-section" aria-labelledby="found-h">
            <h2 id="found-h">Found in your resume</h2>
            {Object.entries(groupedSkills).map(([category, skills]) => (
              <div key={category} style={{ marginBottom: 14 }}>
                <h3 style={{ font: "600 13px/1 var(--cc-cond)", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--cc-muted)", margin: "0 0 8px" }}>{category}</h3>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                  {skills.map((skill) => (
                    <span key={skill} className="ltag" style={{ textTransform: "capitalize" }}>{skill}<span style={{ font: "600 14px/1 var(--cc-cond)", color: "var(--cc-muted)", marginLeft: 4 }}>{analysis.skill_strength?.[skill] ?? "—"}</span></span>
                  ))}
                </div>
              </div>
            ))}
          </section>
        </>
      )}

      {activeTab === "jobs" && (
        <>
          <div className="cc-title"><div><h1>Job matches</h1><p>Jobs posted on IntelliHire, ranked against your resume. Open a row to see the skills behind its score.</p></div></div>
          {renderSimulationBlock()}
          {matchBoard(recommendations, "jb", true, `${recommendations.length} matches`)}
        </>
      )}

      {activeTab === "live_jobs" && (
        <>
          <div className="cc-title"><div><h1>Live jobs</h1><p>Current openings from Remotive, Himalayas, Jobicy and Adzuna, ranked against your resume.</p></div></div>
          {!analysis ? (
            <div className="cc-panel cc-empty"><h3>Upload your resume first</h3><p style={{ margin: 0 }}>Live jobs are ranked against it.</p></div>
          ) : (
            <>
              <div className="cc-toolbar">
                <label className="cc-field" htmlFor="live-jobs-market">Job market
                  <select id="live-jobs-market" value={liveJobsLocation} onChange={(e) => setLiveJobsLocation(e.target.value)}>
                    <option value="in">India</option>
                    <option value="us">United States</option>
                    <option value="gb">United Kingdom</option>
                    <option value="au">Australia</option>
                    <option value="ca">Canada</option>
                  </select>
                </label>
                <button type="button" className="btn btn-primary" onClick={fetchLiveJobs} disabled={isFetchingLiveJobs} style={{ minHeight: 38, padding: "0 16px" }}>
                  {isFetchingLiveJobs ? <RefreshCw size={16} className="animate-spin" aria-hidden="true" /> : <Globe size={16} aria-hidden="true" />}
                  {isFetchingLiveJobs ? "Searching…" : hasSearchedLiveJobs ? "Search again" : "Find live jobs"}
                </button>
                <div style={{ marginLeft: "auto" }}><WeeklyEmailToggle onNotice={setNotice} /></div>
              </div>
              {renderSimulationBlock()}

              <div className="board-frame" aria-busy={isFetchingLiveJobs}>
                <div className="board-scroll">
                  <table className="board">
                    <caption>
                      {isFetchingLiveJobs ? "Searching job boards…" : liveJobs.length ? `${liveJobs.length} openings · ${liveJobsSources.join(", ")}${liveJobsCached ? " · saved from earlier" : ""}` : "Live openings"}
                    </caption>
                    <thead><tr><th scope="col">Match</th><th scope="col">Role</th><th scope="col" className="opt">City</th><th scope="col" className="opt">Source</th><th scope="col" className="acts"><span className="sr-only">Actions</span></th></tr></thead>
                    <tbody>
                      {isFetchingLiveJobs && <tr className="empty"><td colSpan={5}><span className="lamp" aria-hidden="true" />Checking Remotive, Himalayas, Jobicy and Adzuna. This can take up to half a minute.</td></tr>}
                      {!isFetchingLiveJobs && liveJobsError && <tr className="empty"><td colSpan={5} className="red" role="alert">{liveJobsError}</td></tr>}
                      {!isFetchingLiveJobs && !liveJobsError && !hasSearchedLiveJobs && <tr className="empty"><td colSpan={5}>Pick a job market and press Find live jobs.</td></tr>}
                      {!isFetchingLiveJobs && !liveJobsError && hasSearchedLiveJobs && liveJobs.length === 0 && <tr className="empty"><td colSpan={5}>No openings matched your skills in this market. Try another market.</td></tr>}
                      {!isFetchingLiveJobs && liveJobs.map((job, idx) => {
                        const key = `lv${idx}`;
                        const open = openRow === key;
                        const score = Math.round(getMatchScore(job) || 0);
                        return (
                          <React.Fragment key={key}>
                            <tr className={open ? "row-open" : undefined}>
                              <td className={`num ${scoreTone(score)}`}><Flap value={score} /></td>
                              <td className="wrap">
                                <button type="button" className="rowlink" aria-expanded={open} onClick={() => toggleRow(key)}>
                                  <span className="main">{job.title}</span><span className="sub">{job.company}</span>
                                </button>
                              </td>
                              <td className="opt wrap dim" style={{ maxWidth: 220 }}>{job.location || "Remote"}</td>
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
                                {job.salary && <p><b style={{ color: "var(--cc-letter)" }}>{job.salary}</b></p>}
                                {job.description && <p>{job.description.length > 420 ? `${job.description.slice(0, 420)}…` : job.description}</p>}
                                {job.matched_skills?.length > 0 && <p>{job.matched_skills.map((s) => <span key={s} className="btag have">{s}</span>)}</p>}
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
          )}
        </>
      )}

      {activeTab === "tracker" && <ApplicationTracker onNotice={setNotice} />}
      {activeTab === "learn" && <LearningPlan onNotice={setNotice} />}
      {activeTab === "ai_feedback" && <ResumeFeedback resumeId={analysis?.resume_id} jobs={recommendations || []} onTabChange={setActiveTab} />}

      <Notice notice={notice} onClose={() => setNotice(null)} />
    </DashShell>
  );
};

export default CandidateDashboard;
