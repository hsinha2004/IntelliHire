from collections import Counter
from datetime import datetime
from typing import List, Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from core import (current_recruiter, current_user, jobs_collection, oid, own_job,
                  parse_mongo_id, read_pdf_upload, remove_resumes, resumes_collection, users_collection)
from nlp import nlp_pipeline, read_resume_pdf
from routes.applications import score_against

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
def create_job(job: JobCreate, user: dict = Depends(current_recruiter)):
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


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user: dict = Depends(current_user)):
    """Get job details"""
    job = jobs_collection.find_one({"_id": oid(job_id)})
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    return {
        "job_id": str(job["_id"]),
        "title": job["title"],
        "company": job["company"],
        "description": job["description"],
        "location": job.get("location"),
        "job_type": job.get("job_type"),
        "experience_required": job.get("experience_required"),
        "required_skills": job.get("required_skills", [])
    }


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
    resumes_collection.update_many(
        {"applied_jobs": job_id},
        {"$pull": {"applied_jobs": job_id}, "$unset": {f"application_status.{job_id}": ""}}
    )


MAX_FILES_PER_UPLOAD = 20
MAX_UPLOADS_PER_JOB = 200  # each one is a PDF on the server's disk, like MAX_RESUMES for candidates


@router.post("/jobs/{job_id}/upload-candidates")
def upload_recruiter_candidates(job_id: str, files: List[UploadFile] = File(...), user: dict = Depends(current_recruiter)):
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

@router.get("/jobs/{job_id}/candidates")
def get_matching_candidates(job_id: str, min_score: float = 0.0, user: dict = Depends(current_recruiter)):
    """Get matching candidates for one of the recruiter's jobs"""
    job = own_job(job_id, user)

    # Only candidates who applied, or those uploaded by the recruiter for this job
    resumes = list(resumes_collection.find({"$or": [{"applied_jobs": job_id}, {"job_id": job_id}]}))
    # Applicants' account names; CVs the recruiter uploaded have no account and show their file name.
    names = {str(u["_id"]): u.get("name") for u in users_collection.find(
        {"_id": {"$in": [ObjectId(r["user_id"]) for r in resumes if ObjectId.is_valid(r.get("user_id", ""))]}}, {"name": 1})}
    matches = []

    for resume in resumes:
        # The same scoring the candidate sees in their tracker for this job.
        m = score_against(resume, job.get("title", ""), job.get("description", "")) or {"score": 0.0, "matched_skills": [], "missing_skills": []}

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
                "status": status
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
def update_candidate_status(job_id: str, resume_id: str, request: StatusUpdateRequest, user: dict = Depends(current_recruiter)):
    """Update candidate pipeline status"""
    own_job(job_id, user)
    result = resumes_collection.update_one(
        {"_id": oid(resume_id), "$or": [{"applied_jobs": job_id}, {"job_id": job_id}]},
        {"$set": {f"application_status.{job_id}": request.status}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Candidate not found for this job")

    return {"message": "Status updated successfully", "status": request.status}

