import asyncio
from collections import Counter
from datetime import datetime
from typing import Annotated, List, Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, StringConstraints
from core import (applications_collection, approved_recruiter, current_recruiter, daily_caps, jobs_collection,
                  messages_collection, oid, own_job, parse_mongo_id, read_pdf_upload, remove_resumes, resumes_collection,
                  users_collection)
from nlp import KEPT_TEXT_CHARS, WEIGHTS, nlp_pipeline, read_resume_pdf
from routes.applications import (MESSAGE_DAILY_LIMIT, MessageBody, NO_MESSAGES, add_message, conversation, message_counts,
                                 stored_score, sync_portal_stages, track_portal_application)
from routes.digest import job_row, notify, one_line

router = APIRouter()

# Length caps keep one huge posting from stalling scoring for every candidate. Only spaces counts as empty.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]

class JobCreate(BaseModel):
    title: Name
    company: Name
    description: Description
    location: Optional[str] = Field(None, max_length=200)
    job_type: Optional[str] = Field("full-time", max_length=50)
    experience_required: Optional[str] = Field(None, max_length=200)

class JobUpdate(BaseModel):
    title: Optional[Name] = None
    company: Optional[Name] = None
    description: Optional[Description] = None
    location: Optional[str] = Field(None, max_length=200)
    job_type: Optional[str] = Field(None, max_length=50)
    experience_required: Optional[str] = Field(None, max_length=200)
    must_have_skills: Optional[List[Annotated[str, StringConstraints(max_length=60)]]] = Field(None, max_length=50)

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
    """The current recruiter's jobs, each with its count of non-rejected candidates and of unread replies"""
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
    replies = message_counts({"job_id": {"$in": list(job_ids)}}, "job_id", "candidate")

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
            "must_have_skills": j.get("must_have_skills", []),
            "created_at": j.get("created_at"),
            "closed_at": j.get("closed_at"),
            "unread": replies.get(str(j["_id"]), NO_MESSAGES)["unread"],
            "candidates_count": counts[str(j["_id"])],
            "live": bool(user.get("approved")),  # candidates only see jobs of approved recruiters
        }
        for j in jobs
    ]


@router.put("/jobs/{job_id}")
def update_job(job_id: str, job_update: JobUpdate, user: dict = Depends(approved_recruiter)):
    """Update an existing job posting. Must-have skills are picked from the ones found in its text."""
    job = own_job(job_id, user)
    update_data = {k: v for k, v in job_update.model_dump().items() if v is not None}

    if "title" in update_data or "description" in update_data:
        text = f"{update_data.get('title', job['title'])} {update_data.get('description', job['description'])}"
        update_data["required_skills"] = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text))
    if "required_skills" in update_data or "must_have_skills" in update_data:
        wanted = update_data.get("must_have_skills", job.get("must_have_skills", []))
        found = update_data.get("required_skills", job.get("required_skills", []))
        update_data["must_have_skills"] = sorted(set(wanted) & set(found))

    if update_data:
        jobs_collection.update_one({"_id": oid(job_id)}, {"$set": update_data})

    return parse_mongo_id(jobs_collection.find_one({"_id": oid(job_id)}))


class ClosedState(BaseModel):
    closed: bool

@router.put("/jobs/{job_id}/closed")
def close_job(job_id: str, body: ClosedState, user: dict = Depends(current_recruiter)):
    """A closed job takes no new applications and leaves the candidates' list; its applicants, notes and messages stay."""
    own_job(job_id, user)
    closed_at = datetime.utcnow() if body.closed else None
    jobs_collection.update_one({"_id": oid(job_id)}, {"$set": {"closed_at": closed_at}})
    return {"closed_at": closed_at}


@router.delete("/jobs/{job_id}")
def delete_job(job_id: str, user: dict = Depends(current_recruiter)):
    """Delete a job, the resumes uploaded for it, and candidates' applications to it"""
    own_job(job_id, user)
    remove_job(job_id)
    return {"message": "Job deleted successfully"}


def remove_job(job_id: str):
    # First the news the applicants have not had: an email still waiting for Undo, and the decision in their tracker.
    for r in list(resumes_collection.find({"applied_jobs": job_id}, {"user_id": 1})):
        send_status_email(str(r["_id"]), job_id)
        sync_portal_stages({"id": r["user_id"]}, list(applications_collection.find({"user_id": r["user_id"], "job_id": job_id})))
    jobs_collection.delete_one({"_id": oid(job_id)})
    messages_collection.delete_many({"job_id": job_id})
    remove_resumes({"job_id": job_id, "user_id": "recruiter_upload"})
    users_collection.update_many({f"withdrawn.{job_id}": {"$exists": True}}, {"$unset": {f"withdrawn.{job_id}": ""}})
    per_job = [f"{f}.{job_id}" for f in ("application_status", "status_at", "applied_at", "job_scores", "recruiter_notes", "emailed_status")]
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
            "extracted_text": raw_text[:KEPT_TEXT_CHARS],
            "skills": skills,
            "created_at": datetime.utcnow()
        })
        if not jobs_collection.find_one({"_id": oid(job_id)}, {"_id": 1}):  # deleted while this CV was being read
            remove_resumes({"job_id": job_id, "user_id": "recruiter_upload"})
            raise HTTPException(status_code=404, detail="This job was deleted, so its CVs were not kept.")
        uploaded.append(str(res.inserted_id))

    return {"message": f"Successfully uploaded {len(uploaded)} candidates", "inserted_ids": uploaded}


@router.delete("/jobs/{job_id}/candidates/{resume_id}")
def remove_uploaded_candidate(job_id: str, resume_id: str, user: dict = Depends(current_recruiter)):
    """Deletes one CV the recruiter uploaded: added by mistake, or its owner asked for it to go. Applicants withdraw themselves."""
    own_job(job_id, user)
    uploaded = {"_id": oid(resume_id), "job_id": job_id, "user_id": "recruiter_upload"}
    if not resumes_collection.find_one(uploaded, {"_id": 1}):
        raise HTTPException(status_code=404, detail="That CV is not one you uploaded for this job.")
    remove_resumes(uploaded)
    return {"message": "CV removed"}


@router.get("/jobs/{job_id}/candidates")
def get_matching_candidates(job_id: str, user: dict = Depends(approved_recruiter)):
    """Get matching candidates for one of the recruiter's jobs"""
    job = own_job(job_id, user)

    # Only candidates who applied, or those uploaded by the recruiter for this job; never their saved live jobs
    resumes = list(resumes_collection.find({"$or": [{"applied_jobs": job_id}, {"job_id": job_id}]}, {"live_job_cache": 0}))
    # Applicants' account names; CVs the recruiter uploaded have no account and show their file name.
    names = {str(u["_id"]): u.get("name") for u in users_collection.find(
        {"_id": {"$in": [ObjectId(r["user_id"]) for r in resumes if ObjectId.is_valid(r.get("user_id", ""))]}}, {"name": 1})}
    matches = []
    messages = message_counts({"job_id": job_id}, "candidate_id", "candidate")

    for resume in resumes:
        # The same scoring the candidate sees in their tracker for this job.
        m = stored_score(resume, job)

        matches.append({
            "resume_id": str(resume["_id"]),
            "user_id": resume.get("user_id"),
            "name": names.get(resume.get("user_id")),
            "filename": resume.get("filename"),
            "similarity_score": m["score"],
            "matched_skills": m["matched_skills"],
            "missing_skills": m["missing_skills"],
            "skills": resume.get("skills", []),  # all of them, so the filter also finds ones the job does not ask for
            "years": m.get("years"),
            "parts": m.get("parts"),
            **messages.get(resume.get("user_id"), NO_MESSAGES),
            "status": resume.get("application_status", {}).get(job_id, "pending"),
            "status_at": resume.get("status_at", {}).get(job_id),  # when it reached this status; absent on older ones
            "applied_at": resume.get("applied_at", {}).get(job_id),  # a mis-click and Undo changes status_at, never this
            "note": resume.get("recruiter_notes", {}).get(job_id, ""),
        })

    matches.sort(key=lambda x: x["similarity_score"], reverse=True)

    return {
        "job_id": job_id,
        "job_title": job.get("title"),
        "must_have_skills": job.get("must_have_skills", []),
        "points": {part: round(WEIGHTS[part] * 100) for part in ("skills", "fit")},  # the most each can add, for the score's explanation
        "candidates": matches
    }

class StatusUpdateRequest(BaseModel):
    status: Literal["pending", "shortlisted", "accepted", "rejected"]

@router.put("/jobs/{job_id}/candidates/{resume_id}/status")
def update_candidate_status(job_id: str, resume_id: str, request: StatusUpdateRequest, background: BackgroundTasks,
                            user: dict = Depends(approved_recruiter)):
    """Update candidate pipeline status; an applicant is emailed when shortlisted, accepted or rejected, after
    STATUS_EMAIL_DELAY so the recruiter can undo a mis-click by setting the status back."""
    own_job(job_id, user)
    before = resumes_collection.find_one_and_update(
        {"_id": oid(resume_id), "$or": [{"applied_jobs": job_id}, {"job_id": job_id}]},
        {"$set": {f"application_status.{job_id}": request.status, f"status_at.{job_id}": datetime.utcnow()}},
        projection={"user_id": 1},
    )
    if not before:
        raise HTTPException(status_code=404, detail="This candidate is no longer applying to this job. They may have withdrawn.")
    if before.get("user_id") != "recruiter_upload":
        background.add_task(email_status_later, resume_id, job_id, STATUS_EMAIL_DELAY)

    return {"message": "Status updated successfully", "status": request.status, "email_delay": STATUS_EMAIL_DELAY}

STATUS_EMAILS = {  # subject, the news, the word on the board, what comes next
    "shortlisted": ("You've been shortlisted: {role}", "{company} has put you on the shortlist for this job.", "Shortlisted",
                    "The recruiter may write to you about the next step, so check this inbox over the coming days."),
    "accepted": ("Your application was accepted: {role}", "{company} has accepted your application.", "Accepted",
                 "The recruiter should contact you about what happens next."),
    "rejected": ("Update on your application: {role}", "{company} is not taking your application for this job further.", "Not selected",
                 "Thank you for applying. Other jobs that match your resume are on the Jobs tab of your dashboard."),
}

STATUS_EMAIL_DELAY = 30  # seconds; the dashboard offers Undo for less than this

STATUS_EMAIL_RETRIES = (60, 600)  # seconds between tries when the email cannot be sent

async def email_status_later(resume_id: str, job_id: str, delay: float):
    # shortcut: the waits live in this process, so a restart during one drops the email; use a job queue if that matters.
    for wait in (delay, *STATUS_EMAIL_RETRIES):
        await asyncio.sleep(wait)
        if await asyncio.to_thread(send_status_email, resume_id, job_id):
            return

def send_status_email(resume_id: str, job_id: str) -> bool:
    """Emails the status the application has now, unless the candidate was already emailed about it. So an undo
    within the delay sends nothing, and Shortlist then Accept sends only Accepted. False when sending failed."""
    resume = resumes_collection.find_one({"_id": oid(resume_id), "applied_jobs": job_id}, {"application_status": 1, "emailed_status": 1})
    status = resume and resume.get("application_status", {}).get(job_id)
    if status not in STATUS_EMAILS:
        return True
    # Claimed atomically, so two waiting changes cannot both send it.
    field = f"emailed_status.{job_id}"
    claimed = resumes_collection.find_one_and_update(
        {"_id": oid(resume_id), f"application_status.{job_id}": status, field: {"$ne": status}},
        {"$set": {field: status}}, projection={"user_id": 1})
    job = jobs_collection.find_one({"_id": oid(job_id)}, {"title": 1, "company": 1, "location": 1})
    if not claimed or not job:
        return True
    subject, news, word, next_step = STATUS_EMAILS[status]
    if notify(claimed["user_id"], subject.format(role=f"{job['title']} at {job['company']}"),
              f"{news.format(company=one_line(job['company']))}\n\n{job_row(job, word)}\n\n{next_step}"):
        return True
    before = resume.get("emailed_status", {}).get(job_id)  # give the claim back, so the next try sends it
    resumes_collection.update_one({"_id": oid(resume_id), field: status}, {"$set": {field: before}} if before else {"$unset": {field: ""}})
    return False

class CandidateNote(BaseModel):
    note: str = Field(max_length=2000)

@router.put("/jobs/{job_id}/candidates/{resume_id}/note")
def save_candidate_note(job_id: str, resume_id: str, body: CandidateNote, user: dict = Depends(approved_recruiter)):
    """The recruiter's private note on one applicant. Candidates never see it; it goes when the job is deleted."""
    own_job(job_id, user)
    note = body.note.strip()
    update = {"$set": {f"recruiter_notes.{job_id}": note}} if note else {"$unset": {f"recruiter_notes.{job_id}": ""}}
    if not resumes_collection.update_one({"_id": oid(resume_id), "$or": [{"applied_jobs": job_id}, {"job_id": job_id}]},
                                         update).matched_count:
        raise HTTPException(status_code=404, detail="This candidate is no longer applying to this job. They may have withdrawn.")
    return {"note": note}

def applicant(job_id: str, resume_id: str) -> str:
    """The account id of someone applying to the job; 404 for a CV the recruiter uploaded, which has no account."""
    resume = resumes_collection.find_one({"_id": oid(resume_id), "applied_jobs": job_id}, {"user_id": 1})
    if not resume:
        raise HTTPException(status_code=404, detail="This candidate is no longer applying to this job.")
    return resume["user_id"]

@router.get("/jobs/{job_id}/candidates/{resume_id}/messages")
def read_candidate_messages(job_id: str, resume_id: str, user: dict = Depends(approved_recruiter)):
    own_job(job_id, user)
    return conversation(job_id, applicant(job_id, resume_id), "recruiter")

@router.post("/jobs/{job_id}/candidates/{resume_id}/message")
def message_candidate(job_id: str, resume_id: str, body: MessageBody, user: dict = Depends(approved_recruiter)):
    """Puts the recruiter's own message in the candidate's tracker and emails it. The candidate can answer only on the
    site, so neither side sees the other's address."""
    job, candidate = own_job(job_id, user), applicant(job_id, resume_id)
    with daily_caps([(f"msg:{user['id']}", MESSAGE_DAILY_LIMIT,
                      f"Daily message limit reached ({MESSAGE_DAILY_LIMIT}). It resets at midnight UTC.")]):
        track_portal_application({"id": candidate}, job)  # they may have removed the row, and it is where they read and answer
        message = add_message(job_id, candidate, "recruiter", body.message)
    quoted = "\n".join(f"> {line}" for line in body.message.splitlines())  # never read as our own words
    emailed = notify(candidate, f"Message from {job['company']} about {job['title']}",
                     f"{one_line(user.get('name')) or 'The recruiter'} at {one_line(job['company'])} wrote to you about your "
                     f"application for {one_line(job['title'])}:\n\n{quoted}\n\n"
                     "You can answer on IntelliHire; replies to this email reach nobody. We pass messages on and don't check "
                     "them. Never pay a fee or share a password to get a job.", automatic=False, button="Reply on IntelliHire")
    return {**message, "emailed": emailed}
