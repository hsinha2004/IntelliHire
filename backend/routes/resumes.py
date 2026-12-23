import hashlib
import os
import re
from collections import Counter
from datetime import datetime, timedelta
from typing import Optional

import httpx
from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field, ValidationError
from pymongo.errors import DuplicateKeyError

from core import (active_resume, ai_feedback_cache, current_user, ai_json, daily_caps, jobs_collection, messages_collection,
                  note_failure, oid, own_resume, read_pdf_upload, remove_resumes, resumes_collection, ai_quota,
                  approved_recruiter_ids, users_collection, with_learned)
from nlp import ALL_SKILLS, KEPT_TEXT_CHARS, nlp_pipeline, read_resume_pdf
from routes.applications import JOB_FIELDS, BulletRewrite, score_against, score_job, stored_score, track_portal_application
from routes.digest import job_row, notify

router = APIRouter()

class ResumeFeedbackRequest(BaseModel):
    job_id: Optional[str] = None
    job_description: Optional[str] = Field(None, max_length=20000)

class SectionFeedback(BaseModel):
    section: str
    score: int
    issues: list[str]
    rewritten: str
    bullet_rewrites: list[BulletRewrite]

class ResumeFeedbackResponse(BaseModel):
    overall_score: int
    overall_summary: str
    strongest_section: str
    weakest_section: str
    tone_feedback: str
    match_score: Optional[int] = None
    match_label: Optional[str] = None
    sections: list[SectionFeedback]
    top_missing_keywords: list[str]
    ats_tips: list[str]

def build_feedback_prompt(resume_text: str, job_description: Optional[str]) -> str:
    job_str = job_description if job_description else "None provided."
    # No "be extremely critical / never round" lines: with them the same CV scored 42 on some runs and 58 on others.
    return f"""You are an expert resume coach and ATS optimization specialist. Analyze the provided resume — and job description if given.

Return ONLY a valid JSON object with no markdown fences, no backticks, and no text before or after the JSON.

RESUME:
{resume_text}

JOB DESCRIPTION (if provided):
{job_str}

Return this exact JSON schema:

{{
  "overall_score": <integer 0-100>,
  "overall_summary": "<2-3 sentences on overall quality>",
  "strongest_section": "<best section name>",
  "weakest_section": "<weakest section name>",
  "tone_feedback": "<1-2 sentences on writing tone and confidence>",

  "match_score": <integer 0-100 if job given, else null>,
  "match_label": "<'Excellent Match' | 'Good Match' | 'Partial Match' | 'Poor Match' | null>",

  "sections": [
    {{
      "section": "<Section name>",
      "score": <integer 0-100>,
      "issues": ["<issue as complete sentence>"],
      "rewritten": "<fully rewritten section with active verbs; metrics only from the resume, else [X] placeholders>",
      "bullet_rewrites": [
        {{
          "original": "<exact original bullet>",
          "rewritten": "<improved bullet: action verb + result + metric from the resume, or an [X] placeholder>",
          "reason": "<one sentence explaining improvement>"
        }}
      ]
    }}
  ],

  "top_missing_keywords": ["<keyword>"],
  "ats_tips": ["<actionable ATS tip as complete sentence>"]
}}

Rules:
- All arrays must be arrays, never null or a string
- match_score and match_label: only when job given, else null
- sections: one entry for every section the resume has (contact details excepted), named Summary, Experience, Projects, Skills, Education or Certifications, in that order; never skip one the resume has
- overall_score = weighted average of section scores
- ats_tips: always 3-5 items
- Never invent numbers, metrics, employers, tools or achievements the resume does not state. Where a metric would help but the resume has none, write a placeholder such as "[X]%" or "[N] users" for the candidate to fill in
- Do NOT output markdown, code fences, or any text outside the JSON
"""

MAX_RESUMES = 20  # each one is a PDF on the server's disk
# Accounts are free (a "+" address is a new one), so the per-account cap alone would let one person fill the disk.
# Generous, because a whole campus can share one IP.
UPLOAD_IP_DAILY_LIMIT = 50

@router.post("/upload-resume/")
def upload_resume(file: UploadFile = File(...), user: dict = Depends(current_user)):
    """Upload and analyze resume"""
    if resumes_collection.count_documents({"user_id": user["id"]}) >= MAX_RESUMES:
        raise HTTPException(status_code=400, detail=f"You can keep up to {MAX_RESUMES} resumes. Delete an old one first.")
    content = read_pdf_upload(file)
    if content is None:
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    with daily_caps([(f"upload:{user['ip']}", UPLOAD_IP_DAILY_LIMIT, "Too many resumes uploaded from your network today. "
                      "It resets at midnight UTC.")] if user.get("ip") else []):
        file_path, raw_text, skills = read_resume_pdf(content)
    skill_strength = nlp_pipeline.calculate_skill_strength(raw_text, skills)
    recommendations = nlp_pipeline.get_skill_recommendations(skills)

    resume_doc = {
        "user_id": user["id"],
        "filename": file.filename,
        "file_path": file_path,
        "extracted_text": raw_text[:KEPT_TEXT_CHARS],
        "skills": skills,
        "skill_strength": skill_strength,
        "skill_gaps": recommendations,
        "applied_jobs": [],
        "created_at": datetime.utcnow()
    }
    result = resumes_collection.insert_one(resume_doc)
    # A new upload is the one scores use. No account: it was deleted while the PDF was being read, so nothing may stay.
    if not users_collection.update_one({"_id": oid(user["id"])}, {"$unset": {"active_resume_id": ""}}).matched_count:
        remove_resumes({"_id": result.inserted_id})
        raise HTTPException(status_code=404, detail="This account was deleted, so the resume was not kept.")

    return {
        "resume_id": str(result.inserted_id),
        "filename": file.filename,
        "skills": skills,
        "skill_strength": with_github(skill_strength, user),
        "github": user.get("github"),
    }


@router.get("/resumes/{resume_id}")
def get_resume(resume_id: str, user: dict = Depends(current_user)):
    """Get resume analysis"""
    resume = own_resume(resume_id, user)
    return {
        "resume_id": str(resume["_id"]),
        "user_id": resume["user_id"],
        "filename": resume["filename"],
        "skills": resume.get("skills"),
        "skill_strength": with_github(resume.get("skill_strength"), user),
        "github": user.get("github"),
        "applied_jobs": resume.get("applied_jobs", []),
        "application_status": resume.get("application_status", {}),
        "created_at": resume.get("created_at")
    }


@router.get("/users/{user_id}/resumes")
def get_user_resumes(user_id: str, user: dict = Depends(current_user)):
    """All resumes of the user, oldest first; `active` marks the one match scores use"""
    if user_id != user["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    resumes = list(resumes_collection.find({"user_id": user_id}, {"extracted_text": 0, "live_job_cache": 0}).sort("created_at", 1))  # skip the big fields
    active = (active_resume(user_id) or {}).get("_id")
    return [
        {
            "resume_id": str(r["_id"]),
            "filename": r["filename"],
            "active": r["_id"] == active,
            "skills": r.get("skills"),
            "skill_strength": r.get("skill_strength"),
            "applied_jobs": r.get("applied_jobs", []),
            "application_status": r.get("application_status", {}),
            "created_at": r.get("created_at")
        }
        for r in resumes
    ]

@router.put("/resumes/{resume_id}/active")
def use_resume(resume_id: str, user: dict = Depends(current_user)):
    """Makes an older upload the one that match scores, the AI tools and the weekly email use."""
    own_resume(resume_id, user)
    users_collection.update_one({"_id": oid(user["id"])}, {"$set": {"active_resume_id": resume_id}})
    return {"active": resume_id}


def recruiter_record(resume: dict, job_id: str) -> dict:
    """What the recruiter decided and wrote about an application, by field."""
    return {f: resume[f][job_id] for f in ("application_status", "recruiter_notes", "emailed_status") if job_id in resume.get(f, {})}


@router.post("/resumes/{resume_id}/apply/{job_id}")
def apply_to_job(resume_id: str, job_id: str, background: BackgroundTasks, user: dict = Depends(current_user)):
    """Apply to a job using a resume"""
    resume = own_resume(resume_id, user)
    job = jobs_collection.find_one({"_id": oid(job_id), "recruiter_id": {"$in": approved_recruiter_ids()}},
                                   JOB_FIELDS)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.get("closed_at"):
        raise HTTPException(status_code=409, detail="This job is closed. The recruiter takes no new applications for it.")
    # One application per candidate, whichever resume it was sent with.
    if resumes_collection.find_one({"user_id": user["id"], "applied_jobs": job_id}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="You already applied to this job")
    # A re-application, with whichever resume, keeps the recruiter's earlier decision and note; a first one starts as pending.
    earlier = user.get("withdrawn", {}).get(job_id)
    if not earlier:  # withdrawn before those were kept on the account
        old = resumes_collection.find_one({"user_id": user["id"], f"application_status.{job_id}": {"$exists": True}},
                                          sort=[(f"status_at.{job_id}", -1)])
        earlier = recruiter_record(old, job_id) if old else {}
    status, now = earlier.get("application_status", "pending"), datetime.utcnow()
    # Requests that passed the check above together: $ne stops the same resume, the unique index any other one.
    try:
        applied = resumes_collection.update_one(
            {"_id": oid(resume_id), "applied_jobs": {"$ne": job_id}},
            {"$push": {"applied_jobs": job_id},
             "$set": {f"{field}.{job_id}": value for field, value in
                      {**earlier, "application_status": status, "status_at": now, "applied_at": now}.items()}}).matched_count
    except DuplicateKeyError:
        applied = 0
    if not applied:
        raise HTTPException(status_code=409, detail="You already applied to this job")
    track_portal_application(user, job, resume)
    # The recruiter gets no email for each one, only the summary they chose (digest.py).
    if not earlier:  # only the first time: applying and withdrawing in a loop could use up the site's daily emails
        background.add_task(notify, user["id"], f"Application sent: {job['title']} at {job['company']}",
                            f"Your application has reached the recruiter.\n\n{job_row(job, 'Applied')}\n\n"
                            "They can see your resume and your match score. We'll email you when they shortlist, accept or reject you.")
    return {"message": "Successfully applied to job", "applied": True, "status": status}

@router.post("/resumes/{resume_id}/withdraw/{job_id}")
def withdraw_from_job(resume_id: str, job_id: str, user: dict = Depends(current_user)):
    """Withdraw application from a job"""
    own_resume(resume_id, user)
    # Pulled first, whichever resume applied, so a decision the recruiter makes at this moment is in what is kept.
    sent = resumes_collection.find_one_and_update({"user_id": user["id"], "applied_jobs": job_id}, {"$pull": {"applied_jobs": job_id}},
                                                  projection={"live_job_cache": 0})
    if sent:  # kept on the account, because the resume itself may be deleted next
        users_collection.update_one({"_id": oid(user["id"])}, {"$set": {f"withdrawn.{job_id}": recruiter_record(sent, job_id)}})
        # nobody can open the conversation from the recruiter's side now, so it must not count as unread there
        messages_collection.update_many({"job_id": job_id, "candidate_id": user["id"], "from": "candidate"}, {"$set": {"read": True}})
    return {"message": "Successfully withdrawn from job", "applied": False}

@router.delete("/resumes/{resume_id}")
def delete_resume(resume_id: str, user: dict = Depends(current_user)):
    """Delete a resume, its PDF and its cached AI feedback"""
    if own_resume(resume_id, user).get("applied_jobs"):  # deleting would silently withdraw them and lose recruiters' decisions
        raise HTTPException(status_code=409, detail="This resume has active applications. Withdraw them first, then delete it.")
    remove_resumes({"_id": oid(resume_id)})
    return {"message": "Resume deleted successfully"}

@router.get("/resumes/{resume_id}/pdf")
def get_resume_pdf(resume_id: str, user: dict = Depends(current_user)):
    """Serve the raw PDF to its owner, or to a recruiter whose job it applied to or was uploaded for"""
    resume = resumes_collection.find_one({"_id": oid(resume_id)})
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    job_ids = [ObjectId(j) for j in resume.get("applied_jobs", []) + [resume.get("job_id")] if j and ObjectId.is_valid(j)]
    allowed = resume["user_id"] == user["id"] or user.get("approved") and jobs_collection.count_documents(
        {"_id": {"$in": job_ids}, "recruiter_id": user["id"]}, limit=1
    )
    if not allowed:
        raise HTTPException(status_code=404, detail="Resume not found")
    file_path = resume.get("file_path")
    if not file_path or not os.path.exists(file_path):
        if resume.get("extracted_text"):  # PDFs uploaded before uploads survived rebuilds are gone; their text was kept
            return PlainTextResponse("The original PDF is no longer on the server. This is the text IntelliHire read from it.\n\n" + resume["extracted_text"])
        raise HTTPException(status_code=404, detail="This CV's PDF is no longer on the server. Ask the candidate to upload it again.")
    return FileResponse(file_path, media_type="application/pdf", filename=resume.get("filename", "resume.pdf"))

class SkillGapsRequest(BaseModel):
    job_description: str = Field(min_length=1, max_length=20000)

@router.post("/resumes/{resume_id}/skill-gaps")
def skill_gaps(resume_id: str, body: SkillGapsRequest, user: dict = Depends(current_user)):
    """Skills a pasted job asks for that the resume lacks, and how many it asks for: 0 means none was recognised, not
    that the resume has them all. Local matching, so it is instant and costs no AI call."""
    match = score_against(own_resume(resume_id, user), "", body.job_description) or {"matched_skills": [], "missing_skills": []}
    return {"missing_skills": match["missing_skills"], "asked": len(match["matched_skills"]) + len(match["missing_skills"])}

@router.post("/resumes/{resume_id}/feedback", response_model=ResumeFeedbackResponse)
def get_resume_feedback(resume_id: str, body: ResumeFeedbackRequest, user: dict = Depends(current_user)):
    resume = own_resume(resume_id, user)
    resume_text = resume.get("extracted_text")
    if not resume_text:
        raise HTTPException(status_code=422, detail="Resume has no extracted text")

    job_description = body.job_description
    if not job_description and body.job_id and ObjectId.is_valid(body.job_id):
        job = jobs_collection.find_one({"_id": ObjectId(body.job_id)})
        if job:
            job_description = job.get("description")

    # v3: steadier scoring prompt; older cached reviews were scored on a harsher, jumpier scale
    prompt_hash = hashlib.sha256(f"v3|resume:{resume_text}|job:{job_description}".encode('utf-8')).hexdigest()
    cached_feedback = ai_feedback_cache.find_one({"_id": prompt_hash})
    if cached_feedback:
        try:
            return ResumeFeedbackResponse(**cached_feedback["data"])
        except ValidationError:
            ai_feedback_cache.delete_one({"_id": prompt_hash})  # bad entry: regenerate below

    with ai_quota(user):
        feedback = ai_json(build_feedback_prompt(resume_text, job_description), ResumeFeedbackResponse)

    # Cache only after validation, so a bad response is never served again.
    ai_feedback_cache.replace_one(
        {"_id": prompt_hash},
        {"data": feedback.model_dump(), "resume_id": resume_id, "created_at": datetime.utcnow()},
        upsert=True
    )
    if not resumes_collection.find_one({"_id": resume["_id"]}, {"_id": 1}):  # deleted while the AI was reading it
        ai_feedback_cache.delete_one({"_id": prompt_hash})
    return feedback

@router.get("/resumes/{resume_id}/recommendations")
def get_job_recommendations(resume_id: str, user: dict = Depends(current_user)):
    """Get job recommendations for a resume"""
    resume = with_learned(own_resume(resume_id, user), user)  # same score as the tracker and Live jobs show
    # a job already applied to shows the score its recruiter sees
    sent = {jid: r for r in resumes_collection.find({"user_id": user["id"], "applied_jobs.0": {"$exists": True}}, {"live_job_cache": 0})
            for jid in r["applied_jobs"]}

    # shortcut: scores and sends every job on each call; add a prefilter and pages when jobs reach the hundreds.
    jobs = list(jobs_collection.find({"recruiter_id": {"$in": approved_recruiter_ids()}}))
    recommendations = []

    for job in jobs:
        applied = sent.get(str(job["_id"]))
        if job.get("closed_at") and not applied:
            continue
        m = stored_score(applied, job) if applied else score_job(resume, job)
        recommendations.append({
            "job_id": str(job["_id"]),
            "title": job.get("title"),
            "company": job.get("company"),
            "description": job.get("description", ""),
            "location": job.get("location"),
            "job_type": job.get("job_type"),
            "experience_required": job.get("experience_required"),
            "closed": bool(job.get("closed_at")),
            "must_have": m.get("must_have") or [],
            "years": m.get("years"),
            "similarity_score": m["score"],
            "matched_skills": m["matched_skills"],
            "missing_skills": m["missing_skills"]
        })

    recommendations.sort(key=lambda x: x["similarity_score"], reverse=True)

    return {
        "resume_id": resume_id,
        "recommendations": recommendations
    }


# ============== GITHUB ==============

GITHUB_USER = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})"
GITHUB_REFRESH = timedelta(days=1)
GITHUB_DAILY_LIMIT = 5  # the server may ask GitHub 60 times an hour for everyone together


class GitHubLink(BaseModel):
    username: str = Field("", max_length=39)  # empty unlinks


def with_github(strength: Optional[dict], user: dict) -> dict:
    """Skill strength with public GitHub repos as extra evidence: +5 a repo, at most +20, never past 95."""
    repos = (user.get("github") or {}).get("skills", {})
    return {s: min(95.0, v + min(20, 5 * repos[s])) if s in repos else v for s, v in (strength or {}).items()}


@router.put("/users/me/github")
def link_github(body: GitHubLink, user: dict = Depends(current_user)):
    """Reads the languages and topics of the user's own public, non-fork repos as skill evidence."""
    name = body.username.strip().removeprefix("@")
    me = {"_id": oid(user["id"])}
    if not name:
        users_collection.update_one(me, {"$unset": {"github": ""}})
        return {"github": None}
    if not re.fullmatch(GITHUB_USER, name):  # also keeps the name from changing the URL below
        raise HTTPException(status_code=422, detail="That is not a GitHub username")
    linked = user.get("github") or {}
    if linked.get("username", "").lower() == name.lower() and datetime.utcnow() - linked["fetched_at"] < GITHUB_REFRESH:
        return {"github": linked}
    with daily_caps([(f"gh:{user['id']}", GITHUB_DAILY_LIMIT, "You can link GitHub 5 times a day. Try again tomorrow.")]):
        try:
            r = httpx.get(f"https://api.github.com/users/{name}/repos", timeout=10, headers={"Accept": "application/vnd.github+json"},
                          params={"type": "owner", "sort": "pushed", "per_page": 100})
        except httpx.HTTPError as e:
            note_failure("github", e)
            raise HTTPException(status_code=502, detail="GitHub isn't answering right now. Try again in a few minutes.")
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail=f"There is no GitHub user called {name}")
        if r.status_code != 200:
            note_failure("github", f"HTTP {r.status_code}")
            raise HTTPException(status_code=502, detail="GitHub isn't answering right now. Try again in a few minutes.")
    own = [repo for repo in r.json() if not repo.get("fork")]
    counts = Counter()
    for repo in own:
        language = (repo.get("language") or "").lower()  # GitHub's own field, so a bare "C", "Go" or "Shell" is the language
        text = nlp_pipeline.preprocess_text(" ".join([language, *repo.get("topics", [])]))
        counts.update(set(nlp_pipeline.extract_skills(text)) | ({language} & ALL_SKILLS))
    github = {"username": name, "repos": len(own), "skills": dict(counts), "fetched_at": datetime.utcnow()}
    users_collection.update_one(me, {"$set": {"github": github}})
    return {"github": github}
