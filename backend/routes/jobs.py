import asyncio
import hashlib
from collections import Counter
from datetime import datetime
from typing import List, Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from core import (approved_recruiter, current_recruiter, daily_caps, email_configured, jobs_collection, oid, own_job,
                  parse_mongo_id, read_pdf_upload, remove_resumes, resumes_collection, users_collection)
from nlp import nlp_pipeline, read_resume_pdf
from routes.applications import score_against
from routes.digest import notify_applicant

router = APIRouter()

# Length caps keep one huge posting from stalling scoring for every candidate.
class JobCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    company: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=20000)
    location: Optional[str] = Field(None, max_length=200)
    job_type: Optional[str] = Field("full-time", max_length=50)
    experience_required: Optional[str] = Field(None, max_length=200)

class JobUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    company: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = Field(None, min_length=1, max_length=20000)
    location: Optional[str] = Field(None, max_length=200)
    job_type: Optional[str] = Field(None, max_length=50)
    experience_required: Optional[str] = Field(None, max_length=200)

@router.post("/jobs/")
def create_job(job: JobCreate, user: dict = Depends(approved_recruiter)):
    """Create a new job posting"""
    # Title and description, as score_against reads them, so the shown skills match the scores.
    required_skills = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(f"{job.title} {job.description}"))

    job_doc = {
        "recruiter_id": user["id"],
        "title": job.title,
        "company": job.company,
        "description": job.description,
        "location": job.location,
        "job_type": job.job_type,
        "experience_required": job.experience_required,
        "required_skills": required_skills,
        "created_at": datetime.utcnow()
    }
    result = jobs_collection.insert_one(job_doc)

    return {
        "job_id": str(result.inserted_id),
        "title": job.title,
        "company": job.company,
        "required_skills": required_skills
    }


@router.get("/jobs/")
def get_jobs(user: dict = Depends(current_recruiter)):
    """The current recruiter's jobs, each with its count of non-rejected candidates"""
    jobs = list(jobs_collection.find({"recruiter_id": user["id"]}))
    job_ids = {str(j["_id"]) for j in jobs}

    counts = Counter()
    for r in resumes_collection.find(
        {"$or": [{"applied_jobs": {"$in": list(job_ids)}}, {"job_id": {"$in": list(job_ids)}}]},
        {"applied_jobs": 1, "job_id": 1, "application_status": 1}
    ):
        status = r.get("application_status", {})
        for jid in (set(r.get("applied_jobs", [])) | {r.get("job_id")}) & job_ids:
            if status.get(jid) != "rejected":
                counts[jid] += 1

    return [
        {
            "job_id": str(j["_id"]),
            "title": j["title"],
            "company": j["company"],
            "description": j.get("description", ""),
            "location": j.get("location"),
            "job_type": j.get("job_type"),
            "experience_required": j.get("experience_required"),
            "required_skills": j.get("required_skills", []),
            "created_at": j.get("created_at"),
            "candidates_count": counts[str(j["_id"])],
            "live": bool(user.get("approved")),  # candidates only see jobs of approved recruiters
        }
        for j in jobs
    ]


@router.put("/jobs/{job_id}")
def update_job(job_id: str, job_update: JobUpdate, user: dict = Depends(current_recruiter)):
    """Update an existing job posting"""
    job = own_job(job_id, user)
    update_data = {k: v for k, v in job_update.model_dump().items() if v is not None}

    if "title" in update_data or "description" in update_data:
        text = f"{update_data.get('title', job['title'])} {update_data.get('description', job['description'])}"
        update_data["required_skills"] = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text))

    if update_data:
        jobs_collection.update_one({"_id": oid(job_id)}, {"$set": update_data})

    return parse_mongo_id(jobs_collection.find_one({"_id": oid(job_id)}))


@router.delete("/jobs/{job_id}")
def delete_job(job_id: str, user: dict = Depends(current_recruiter)):
    """Delete a job, the resumes uploaded for it, and candidates' applications to it"""
    own_job(job_id, user)
    remove_job(job_id)
    return {"message": "Job deleted successfully"}


def remove_job(job_id: str):
    jobs_collection.delete_one({"_id": oid(job_id)})
    remove_resumes({"job_id": job_id, "user_id": "recruiter_upload"})
    per_job = [f"{f}.{job_id}" for f in ("application_status", "status_at", "job_scores", "recruiter_notes")]
    resumes_collection.update_many(
        {"$or": [{"applied_jobs": job_id}] + [{f: {"$exists": True}} for f in per_job]},
        {"$pull": {"applied_jobs": job_id}, "$unset": {f: "" for f in per_job}}
    )


MAX_FILES_PER_UPLOAD = 20
MAX_UPLOADS_PER_JOB = 200  # each one is a PDF on the server's disk, like MAX_RESUMES for candidates


@router.post("/jobs/{job_id}/upload-candidates")
def upload_recruiter_candidates(job_id: str, files: List[UploadFile] = File(...), user: dict = Depends(approved_recruiter)):
    """Upload multiple resumes directly attached to one of the recruiter's jobs"""
    own_job(job_id, user)
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(status_code=400, detail=f"Upload up to {MAX_FILES_PER_UPLOAD} resumes at a time.")
    held = resumes_collection.count_documents({"job_id": job_id, "user_id": "recruiter_upload"})
    if held + len(files) > MAX_UPLOADS_PER_JOB:
        raise HTTPException(status_code=400, detail=f"A job can hold up to {MAX_UPLOADS_PER_JOB} uploaded resumes. It has {held}.")
    uploaded = []

    for file in files:
        content = read_pdf_upload(file)
        if content is None:
            continue

        file_path, raw_text, skills = read_resume_pdf(content)
        res = resumes_collection.insert_one({
            "user_id": "recruiter_upload",
            "job_id": job_id,
            "filename": file.filename,
            "file_path": file_path,
            "extracted_text": raw_text[:10000],
            "skills": skills,
            "created_at": datetime.utcnow()
        })
        uploaded.append(str(res.inserted_id))

    return {"message": f"Successfully uploaded {len(uploaded)} candidates", "inserted_ids": uploaded}

SCORE_VERSION = 1  # bump when scoring or skill rules change, so stored applicant scores are made again


def job_fingerprint(job: dict) -> str:
    """Changes whenever the job's title or description does, so an edited job is scored afresh."""
    return hashlib.sha256(f"{SCORE_VERSION}|{job.get('title', '')}|{job.get('description', '')}".encode()).hexdigest()[:16]


def stored_score(resume: dict, job: dict) -> dict:
    """The resume's score for this job, made once and kept: a resume never changes, and a new upload is a new resume."""
    job_id, key = str(job["_id"]), job_fingerprint(job)
    kept = (resume.get("job_scores") or {}).get(job_id)
    if kept and kept.get("key") == key:
        return kept
    m = score_against(resume, job.get("title", ""), job.get("description", "")) or {"score": 0.0, "matched_skills": [], "missing_skills": []}
    kept = {"key": key, "score": m["score"], "matched_skills": m["matched_skills"], "missing_skills": m["missing_skills"],
            "parts": m.get("parts")}
    resumes_collection.update_one({"_id": resume["_id"]}, {"$set": {f"job_scores.{job_id}": kept}})
    return kept


@router.get("/jobs/{job_id}/candidates")
def get_matching_candidates(job_id: str, min_score: float = 0.0, user: dict = Depends(current_recruiter)):
    """Get matching candidates for one of the recruiter's jobs"""
    job = own_job(job_id, user)

    # Only candidates who applied, or those uploaded by the recruiter for this job; never their saved live jobs
    resumes = list(resumes_collection.find({"$or": [{"applied_jobs": job_id}, {"job_id": job_id}]}, {"live_job_cache": 0}))
    # Applicants' account names; CVs the recruiter uploaded have no account and show their file name.
    names = {str(u["_id"]): u.get("name") for u in users_collection.find(
        {"_id": {"$in": [ObjectId(r["user_id"]) for r in resumes if ObjectId.is_valid(r.get("user_id", ""))]}}, {"name": 1})}
    matches = []

    for resume in resumes:
        # The same scoring the candidate sees in their tracker for this job.
        m = stored_score(resume, job)

        status = resume.get("application_status", {}).get(job_id, "pending")
        if m["score"] >= min_score:
            matches.append({
                "resume_id": str(resume["_id"]),
                "user_id": resume.get("user_id"),
                "name": names.get(resume.get("user_id")),
                "filename": resume.get("filename"),
                "similarity_score": m["score"],
                "matched_skills": m["matched_skills"],
                "missing_skills": m["missing_skills"],
                "parts": m.get("parts"),
                "status": status,
                "status_at": resume.get("status_at", {}).get(job_id),  # when it reached this status; absent on older ones
                "note": resume.get("recruiter_notes", {}).get(job_id, ""),
            })

    matches.sort(key=lambda x: x["similarity_score"], reverse=True)

    return {
        "job_id": job_id,
        "job_title": job.get("title"),
        "candidates": matches
    }

class StatusUpdateRequest(BaseModel):
    status: Literal["pending", "shortlisted", "accepted", "rejected"]

@router.put("/jobs/{job_id}/candidates/{resume_id}/status")
def update_candidate_status(job_id: str, resume_id: str, request: StatusUpdateRequest, background: BackgroundTasks,
                            user: dict = Depends(current_recruiter)):
    """Update candidate pipeline status; an applicant is emailed when shortlisted, accepted or rejected, after
    STATUS_EMAIL_DELAY so the recruiter can undo a mis-click by setting the status back."""
    job = own_job(job_id, user)
    before = resumes_collection.find_one_and_update(
        {"_id": oid(resume_id), "$or": [{"applied_jobs": job_id}, {"job_id": job_id}]},
        {"$set": {f"application_status.{job_id}": request.status, f"status_at.{job_id}": datetime.utcnow()}},
        projection={"user_id": 1},
    )
    if not before:
        raise HTTPException(status_code=404, detail="This candidate is no longer applying to this job. They may have withdrawn.")
    if before.get("user_id") != "recruiter_upload":
        background.add_task(email_status_later, resume_id, job_id, f"{job['title']} at {job['company']}", STATUS_EMAIL_DELAY)

    return {"message": "Status updated successfully", "status": request.status, "email_delay": STATUS_EMAIL_DELAY}

STATUS_EMAILS = {
    "shortlisted": ("You've been shortlisted: {role}",
                    "Good news: the recruiter shortlisted you for {role}. They may contact you about next steps."),
    "accepted": ("Good news about your application: {role}",
                 "The recruiter accepted your application for {role}. They should contact you about next steps."),
    "rejected": ("Update on your application: {role}",
                 "The recruiter has decided not to move forward with your application for {role}. Thank you for applying.\n"
                 "Other jobs that match your resume are on the Jobs tab of your dashboard."),
}

STATUS_EMAIL_DELAY = 30  # seconds; the dashboard offers Undo for less than this

async def email_status_later(resume_id: str, job_id: str, role: str, delay: float):
    # shortcut: the wait lives in this process, so a restart during it drops the email; use a job queue if that matters.
    await asyncio.sleep(delay)
    await asyncio.to_thread(send_status_email, resume_id, job_id, role)

def send_status_email(resume_id: str, job_id: str, role: str):
    """Emails the status the application has now, unless the candidate was already emailed about it. So an undo
    within the delay sends nothing, and Shortlist then Accept sends only Accepted."""
    resume = resumes_collection.find_one({"_id": oid(resume_id), "applied_jobs": job_id}, {"application_status": 1})
    status = resume and resume.get("application_status", {}).get(job_id)
    if status not in STATUS_EMAILS:
        return
    # Claimed atomically, so two waiting changes cannot both send it.
    claimed = resumes_collection.find_one_and_update(
        {"_id": oid(resume_id), f"application_status.{job_id}": status, f"emailed_status.{job_id}": {"$ne": status}},
        {"$set": {f"emailed_status.{job_id}": status}}, projection={"user_id": 1})
    if claimed:
        subject, text = STATUS_EMAILS[status]
        notify_applicant(claimed["user_id"], subject.format(role=role), text.format(role=role))

class CandidateNote(BaseModel):
    note: str = Field(max_length=2000)

@router.put("/jobs/{job_id}/candidates/{resume_id}/note")
def save_candidate_note(job_id: str, resume_id: str, body: CandidateNote, user: dict = Depends(current_recruiter)):
    """The recruiter's private note on one applicant. Candidates never see it; it goes when the job is deleted."""
    own_job(job_id, user)
    note = body.note.strip()
    update = {"$set": {f"recruiter_notes.{job_id}": note}} if note else {"$unset": {f"recruiter_notes.{job_id}": ""}}
    if not resumes_collection.update_one({"_id": oid(resume_id), "$or": [{"applied_jobs": job_id}, {"job_id": job_id}]},
                                         update).matched_count:
        raise HTTPException(status_code=404, detail="This candidate is no longer applying to this job. They may have withdrawn.")
    return {"note": note}

MESSAGE_DAILY_LIMIT = 50

class CandidateMessage(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

@router.post("/jobs/{job_id}/candidates/{resume_id}/message")
def message_candidate(job_id: str, resume_id: str, body: CandidateMessage, user: dict = Depends(approved_recruiter)):
    """Emails an applicant the recruiter's own message. It comes from IntelliHire, so the recruiter's address stays
    private and the candidate cannot reply by email. The text is not stored."""
    job = own_job(job_id, user)
    resume = resumes_collection.find_one({"_id": oid(resume_id), "applied_jobs": job_id}, {"user_id": 1})
    if not resume:
        raise HTTPException(status_code=404, detail="This candidate is no longer applying to this job.")
    if not body.message.strip():
        raise HTTPException(status_code=422, detail="The message is empty")
    if not email_configured():  # notify_applicant would only log it, and the recruiter would think it was sent
        raise HTTPException(status_code=503, detail="Email is not set up on this server, so messages cannot be sent")
    with daily_caps([(f"msg:{user['id']}", MESSAGE_DAILY_LIMIT,
                      f"Daily message limit reached ({MESSAGE_DAILY_LIMIT}). It resets at midnight UTC.")]):
        try:
            notify_applicant(resume["user_id"], f"Message from {job['company']} about {job['title']}",
                             f"{user.get('name') or 'The recruiter'} at {job['company']} sent you a message about {job['title']}:\n\n"
                             f"----------\n{body.message.strip()}\n----------\n\n"
                             "IntelliHire passes this message on but did not write it. Be careful with links, and never pay a fee "
                             "or share a password to get a job. Replies to this email are not read, so use the contact details "
                             "in the message.", automatic=False)
        except Exception:
            raise HTTPException(status_code=502, detail="Could not send the email, please try again shortly")
    return {"message": "Message sent"}

