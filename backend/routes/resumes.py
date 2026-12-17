import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field, ValidationError

from core import (ai_feedback_cache, current_user, ai_json, jobs_collection, oid, own_resume,
                  read_pdf_upload, remove_resumes, resumes_collection, ai_quota)
from nlp import nlp_pipeline, read_resume_pdf
from routes.applications import BulletRewrite, score_against, track_portal_application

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

class KeywordMatch(BaseModel):
    keyword: str
    matched: bool
    context: str

class ResumeFeedbackResponse(BaseModel):
    overall_score: int
    overall_summary: str
    strongest_section: str
    weakest_section: str
    tone_feedback: str
    match_score: Optional[int] = None
    match_label: Optional[str] = None
    skill_tags: list[str] = []
    matched_skills: list[str] = []
    missing_skills: list[str] = []
    keyword_matches: list[KeywordMatch] = []
    sections: list[SectionFeedback]
    top_missing_keywords: list[str]
    ats_tips: list[str]

def build_feedback_prompt(resume_text: str, job_description: Optional[str]) -> str:
    job_str = job_description if job_description else "None provided."
    return f"""You are an expert resume coach and ATS optimization specialist. Analyze the provided resume — and job description if given.

CRITICAL SCORING INSTRUCTIONS:
- Do NOT round off scores to the nearest 5 or 10 (e.g., avoid giving exactly 80, 85, or 90).
- Calculate exact, highly precise scores (e.g., 73, 86, 91, 68) based on a strict point deduction system.
- Be extremely critical and rigorous. Subtract exact points for every missing keyword, lack of metrics, weak verb, or formatting flaw.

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

  "skill_tags": ["<skill found in resume>", "..."],
  "matched_skills": ["<skill in resume AND job description>", "..."],
  "missing_skills": ["<skill in job description but NOT in resume>", "..."],

  "keyword_matches": [
    {{
      "keyword": "<important keyword from job description>",
      "matched": <true if found in resume, false if not>,
      "context": "<short phrase from resume where it appears, or empty string if not found>"
    }}
  ],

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
- skill_tags: extract 5-12 skills actually present in the resume
- matched_skills and missing_skills: only populate when a job is provided, else use []
- keyword_matches: extract the 8-12 most important keywords from the job description; use [] if no job
- match_score and match_label: only when job given, else null
- overall_score = weighted average of section scores
- ats_tips: always 3-5 items
- Never invent numbers, metrics, employers, tools or achievements the resume does not state. Where a metric would help but the resume has none, write a placeholder such as "[X]%" or "[N] users" for the candidate to fill in
- Do NOT output markdown, code fences, or any text outside the JSON
"""

MAX_RESUMES = 20  # each one is a PDF on the server's disk

@router.post("/upload-resume/")
def upload_resume(file: UploadFile = File(...), user: dict = Depends(current_user)):
    """Upload and analyze resume"""
    if resumes_collection.count_documents({"user_id": user["id"]}) >= MAX_RESUMES:
        raise HTTPException(status_code=400, detail=f"You can keep up to {MAX_RESUMES} resumes. Delete an old one first.")
    content = read_pdf_upload(file)
    if content is None:
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    file_path, raw_text, skills = read_resume_pdf(content)
    skill_strength = nlp_pipeline.calculate_skill_strength(raw_text, skills)
    recommendations = nlp_pipeline.get_skill_recommendations(skills)

    resume_doc = {
        "user_id": user["id"],
        "filename": file.filename,
        "file_path": file_path,
        "extracted_text": raw_text[:10000],
        "skills": skills,
        "skill_strength": skill_strength,
        "skill_gaps": recommendations,
        "applied_jobs": [],
        "created_at": datetime.utcnow()
    }
    result = resumes_collection.insert_one(resume_doc)

    return {
        "resume_id": str(result.inserted_id),
        "filename": file.filename,
        "skills": skills,
        "skill_strength": skill_strength,
        "skill_gaps": recommendations,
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
        "skill_strength": resume.get("skill_strength"),
        "skill_gaps": resume.get("skill_gaps"),
        "applied_jobs": resume.get("applied_jobs", []),
        "application_status": resume.get("application_status", {}),
        "created_at": resume.get("created_at")
    }


@router.get("/users/{user_id}/resumes")
def get_user_resumes(user_id: str, user: dict = Depends(current_user)):
    """Get all resumes for a user"""
    if user_id != user["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    resumes = list(resumes_collection.find({"user_id": user_id}, {"extracted_text": 0, "live_job_cache": 0}))  # skip the big fields
    return [
        {
            "resume_id": str(r["_id"]),
            "filename": r["filename"],
            "skills": r.get("skills"),
            "skill_strength": r.get("skill_strength"),
            "applied_jobs": r.get("applied_jobs", []),
            "application_status": r.get("application_status", {}),
            "created_at": r.get("created_at")
        }
        for r in resumes
    ]

@router.post("/resumes/{resume_id}/apply/{job_id}")
def apply_to_job(resume_id: str, job_id: str, user: dict = Depends(current_user)):
    """Apply to a job using a resume"""
    own_resume(resume_id, user)
    job = jobs_collection.find_one({"_id": oid(job_id)}, {"title": 1, "company": 1, "description": 1, "location": 1})
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    # One application per candidate, whichever resume it was sent with.
    if resumes_collection.find_one({"user_id": user["id"], "applied_jobs": job_id}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="You already applied to this job")
    # A re-application, even with a newer resume, keeps the recruiter's earlier decision; a first one starts as pending.
    earlier = resumes_collection.find_one({"user_id": user["id"], f"application_status.{job_id}": {"$exists": True}},
                                          {"application_status": 1})
    status = earlier["application_status"][job_id] if earlier else "pending"
    resumes_collection.update_one({"_id": oid(resume_id)}, {"$addToSet": {"applied_jobs": job_id},
                                                            "$set": {f"application_status.{job_id}": status}})
    track_portal_application(user, job)
    return {"message": "Successfully applied to job", "applied": True, "status": status}

@router.post("/resumes/{resume_id}/withdraw/{job_id}")
def withdraw_from_job(resume_id: str, job_id: str, user: dict = Depends(current_user)):
    """Withdraw application from a job"""
    own_resume(resume_id, user)
    resumes_collection.update_many({"user_id": user["id"]}, {"$pull": {"applied_jobs": job_id}})  # whichever resume applied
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
    allowed = resume["user_id"] == user["id"] or jobs_collection.count_documents(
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
    """Skills a pasted job asks for that the resume lacks. Local matching, so it is instant and costs no AI call."""
    match = score_against(own_resume(resume_id, user), "", body.job_description)
    return {"missing_skills": match["missing_skills"] if match else []}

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

    # v2: added precise scoring instructions to the prompt
    prompt_hash = hashlib.sha256(f"v2|resume:{resume_text}|job:{job_description}".encode('utf-8')).hexdigest()
    cached_feedback = ai_feedback_cache.find_one({"_id": prompt_hash})
    if cached_feedback:
        try:
            return ResumeFeedbackResponse(**cached_feedback["data"])
        except ValidationError:
            ai_feedback_cache.delete_one({"_id": prompt_hash})  # bad entry: regenerate below

    prompt = build_feedback_prompt(resume_text, job_description)
    with ai_quota(user), ThreadPoolExecutor(3) as pool:
        # One Gemini review can be 20 points off on a short CV; the median of three stayed within 5 (measured live).
        runs = [pool.submit(ai_json, prompt, ResumeFeedbackResponse) for _ in range(3)]
        reviews = [f.result() for f in runs if not f.exception()]
        if not reviews:
            runs[0].result()  # all three failed: re-raise the first error
        # the score the page shows: the job match when a job was given, else the overall score
        reviews.sort(key=lambda r: r.overall_score if r.match_score is None or not job_description else r.match_score)
        feedback = reviews[len(reviews) // 2]

    # Cache only after validation, so a bad response is never served again.
    ai_feedback_cache.replace_one(
        {"_id": prompt_hash},
        {"data": feedback.model_dump(), "resume_id": resume_id, "created_at": datetime.utcnow()},
        upsert=True
    )
    return feedback

@router.get("/resumes/{resume_id}/recommendations")
def get_job_recommendations(resume_id: str, user: dict = Depends(current_user)):
    """Get job recommendations for a resume"""
    resume = own_resume(resume_id, user)

    # shortcut: scores every job on each call; add a prefilter on required_skills when jobs reach the thousands.
    jobs = list(jobs_collection.find())
    recommendations = []

    for job in jobs:
        m = score_against(resume, job.get("title", ""), job.get("description", "")) or {"score": 0.0, "matched_skills": [], "missing_skills": []}
        recommendations.append({
            "job_id": str(job["_id"]),
            "title": job.get("title"),
            "company": job.get("company"),
            "similarity_score": m["score"],
            "matched_skills": m["matched_skills"],
            "missing_skills": m["missing_skills"]
        })

    recommendations.sort(key=lambda x: x["similarity_score"], reverse=True)

    return {
        "resume_id": resume_id,
        "recommendations": recommendations[:10]
    }


@router.get("/users/{user_id}/skill-profile")
def get_user_skill_profile(user_id: str, user: dict = Depends(current_user)):
    """Get comprehensive skill profile for a user"""
    if user_id != user["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    resumes = list(resumes_collection.find({"user_id": user_id}, {"extracted_text": 0, "live_job_cache": 0}))

    if not resumes:
        return {
            "user_id": user_id,
            "total_resumes": 0,
            "all_skills": [],
            "skill_strengths": {},
            "skill_gaps": [],
        }

    all_skills = set()
    all_strengths = {}

    for resume in resumes:
        if resume.get("skills"):
            all_skills.update(resume["skills"])
        if resume.get("skill_strength"):
            for skill, strength in resume["skill_strength"].items():
                if skill not in all_strengths or strength > all_strengths[skill]:
                    all_strengths[skill] = strength

    latest_resume = max(resumes, key=lambda r: r.get("created_at", datetime.min))

    return {
        "user_id": user_id,
        "total_resumes": len(resumes),
        "all_skills": list(all_skills),
        "skill_strengths": all_strengths,
        "skill_gaps": latest_resume.get("skill_gaps", []),
        "last_updated": latest_resume.get("created_at")
    }
