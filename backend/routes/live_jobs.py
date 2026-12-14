import asyncio
import os
import re
from datetime import datetime
from typing import List

import httpx
from fastapi import APIRouter, Depends

from core import current_user, own_resume, resumes_collection
from nlp import nlp_pipeline

router = APIRouter()

def clean_html(raw_html: str) -> str:
    """Removes HTML tags from description strings"""
    if not raw_html: return ""
    cleanr = re.compile('<.*?>')
    cleantext = re.sub(cleanr, ' ', raw_html)
    return ' '.join(cleantext.split())

def is_fresher_role(title: str) -> bool:
    """Filters out any senior/management job titles"""
    if not title: return False
    t = title.lower()
    # If it has any of these, it's NOT a fresher job
    senior_keywords = ["senior", "sr", "principal", "lead", "manager", "director", "head", "architect", "staff", "vp", "president", "experienced", "chief"]
    if any(kw in t.split() or kw + " " in t or " " + kw in t for kw in senior_keywords):
        return False
    return True

async def fetch_live_jobs(skills: List[str], location: str = "in") -> List[dict]:
    search_skills = skills[:5]
    query_string = " ".join(search_skills) if search_skills else "developer"

    adzuna_app_id = os.getenv("ADZUNA_APP_ID")
    adzuna_app_key = os.getenv("ADZUNA_APP_KEY")
    adzuna_url = f"https://api.adzuna.com/v1/api/jobs/{location}/search/1"
    adzuna_params = {
        "app_id": adzuna_app_id,
        "app_key": adzuna_app_key,
        "results_per_page": 30, # Fetch more to account for filtering
        "what": query_string,
        "content-type": "application/json"
    }

    remotive_url = "https://remotive.com/api/remote-jobs"
    remotive_params = {"search": query_string, "limit": 30}

    himalayas_url = "https://himalayas.app/jobs/api"
    himalayas_params = {"q": query_string, "limit": 30}

    jobicy_url = "https://jobicy.com/api/v2/remote-jobs"
    jobicy_params = {"tag": search_skills[0] if search_skills else "developer", "count": 30}

    results = []

    async def fetch_adzuna(client):
        if not (adzuna_app_id and adzuna_app_key):
            return  # Adzuna is optional: skip it when the keys are not configured
        try:
            resp = await client.get(adzuna_url, params=adzuna_params, timeout=10)
            if resp.status_code == 200:
                data = resp.json().get("results", [])
                for item in data:
                    title = item.get("title", "")
                    if not is_fresher_role(title): continue

                    salary_min = item.get("salary_min", "")
                    salary_max = item.get("salary_max", "")
                    salary = f"${salary_min} - ${salary_max}" if salary_min and salary_max else str(salary_min or salary_max or "")
                    company = item.get("company", {}).get("display_name", "")
                    loc = item.get("location", {}).get("display_name", "")
                    results.append({
                        "title": title,
                        "company": company,
                        "description": clean_html(item.get("description", "")),
                        "url": item.get("redirect_url", ""),
                        "location": loc,
                        "salary": salary.strip(),
                        "source": "adzuna"
                    })
        except Exception:
            pass

    async def fetch_remotive(client):
        try:
            resp = await client.get(remotive_url, params=remotive_params, timeout=10)
            if resp.status_code == 200:
                data = resp.json().get("jobs", [])
                for item in data:
                    title = item.get("title", "")
                    if not is_fresher_role(title): continue

                    results.append({
                        "title": title,
                        "company": item.get("company_name", ""),
                        "description": clean_html(item.get("description", "")),
                        "url": item.get("url", ""),
                        "location": item.get("candidate_required_location", ""),
                        "salary": item.get("salary", ""),
                        "source": "remotive"
                    })
        except Exception:
            pass

    async def fetch_himalayas(client):
        try:
            resp = await client.get(himalayas_url, params=himalayas_params, timeout=10)
            if resp.status_code == 200:
                data = resp.json().get("jobs", [])
                for item in data:
                    title = item.get("title", "")
                    if not is_fresher_role(title): continue

                    results.append({
                        "title": title,
                        "company": item.get("companyName", ""),
                        "description": clean_html(item.get("description", "")),
                        "url": item.get("applicationUrl", ""),
                        "location": item.get("location", ""),
                        "salary": "",
                        "source": "himalayas"
                    })
        except Exception:
            pass

    async def fetch_jobicy(client):
        try:
            resp = await client.get(jobicy_url, params=jobicy_params, timeout=10)
            if resp.status_code == 200:
                data = resp.json().get("jobs", [])
                for item in data:
                    title = item.get("jobTitle", "")
                    if not is_fresher_role(title): continue

                    s_min = item.get("annualSalaryMin", "")
                    s_max = item.get("annualSalaryMax", "")
                    salary = f"${s_min} - ${s_max}" if s_min and s_max else str(s_min or s_max or "")
                    results.append({
                        "title": title,
                        "company": item.get("companyName", ""),
                        "description": clean_html(item.get("jobDescription", "")),
                        "url": item.get("url", ""),
                        "location": item.get("jobGeo", ""),
                        "salary": salary.strip(),
                        "source": "jobicy"
                    })
        except Exception:
            pass

    async with httpx.AsyncClient(timeout=10) as client:
        await asyncio.gather(
            fetch_adzuna(client),
            fetch_remotive(client),
            fetch_himalayas(client),
            fetch_jobicy(client),
            return_exceptions=True
        )

    seen = set()
    deduped = []
    for r in results:
        key = (r["title"].lower(), r["company"].lower())
        if key not in seen:
            seen.add(key)
            deduped.append(r)

    return deduped[:50]


def rank_live_jobs(jobs: List[dict], resume_text: str, resume_skills: List[str]) -> List[dict]:
    for job in jobs:
        desc = job.get("description", "")
        title = job.get("title", "")
        full_text = title + " " + desc

        similarity = nlp_pipeline.calculate_similarity(resume_text, desc)

        job_skills = nlp_pipeline.extract_skills(full_text)
        if len(job_skills) > 0:
            overlap_ratio = len(set(resume_skills) & set(job_skills)) / max(len(job_skills), 1)
        else:
            overlap_ratio = 0.0

        final_score = (similarity * 0.6) + (overlap_ratio * 0.4)
        score_val = round(final_score * 100, 1)

        job["match_score"] = score_val
        job["similarity_score"] = score_val  # Required for unified getMatchScore
        job["matched_skills"] = list(set(resume_skills) & set(job_skills))
        job["missing_skills"] = list(set(job_skills) - set(resume_skills))

    jobs.sort(key=lambda x: x.get("match_score", 0), reverse=True)
    return jobs


@router.get("/resumes/{resume_id}/live-jobs")
async def get_live_job_matches(resume_id: str, location: str = "in", limit: int = 20, user: dict = Depends(current_user)):
    resume = own_resume(resume_id, user)
    skills = resume.get("skills", [])
    resume_text = resume.get("extracted_text", "")

    cache = resume.get("live_job_cache")
    if cache and cache.get("location") == location and "cached_at" in cache:
        if (datetime.utcnow() - cache["cached_at"]).total_seconds() < 7200:
            jobs = cache.get("jobs", [])
            return {
                "resume_id": resume_id,
                "total_found": len(jobs),
                "jobs": jobs[:limit],
                "sources_used": list(set(j.get("source") for j in jobs)),
                "cached": True
            }

    raw_jobs = await fetch_live_jobs(skills, location)
    # Ranking runs the embedding model: keep it off the event loop.
    ranked_jobs = await asyncio.to_thread(rank_live_jobs, raw_jobs, resume_text, skills)

    resumes_collection.update_one(
        {"_id": resume["_id"]},
        {"$set": {"live_job_cache": {"jobs": ranked_jobs, "location": location, "cached_at": datetime.utcnow()}}}
    )

    return {
        "resume_id": resume_id,
        "total_found": len(ranked_jobs),
        "jobs": ranked_jobs[:limit],
        "sources_used": list(set(j.get("source") for j in ranked_jobs)),
        "cached": False
    }


@router.get("/live-jobs/search")
async def search_live_jobs(query: str, location: str = "in", limit: int = 20, user: dict = Depends(current_user)):
    raw_jobs = await fetch_live_jobs(query.split(), location)
    return {
        "query": query,
        "total_found": len(raw_jobs),
        "jobs": raw_jobs[:limit],
        "sources_used": list(set(j.get("source") for j in raw_jobs))
    }
