import asyncio
import os
import re
from datetime import datetime
from typing import List, Literal

import httpx
from fastapi import APIRouter, Depends

from core import current_user, own_resume, resumes_collection, with_learned
from routes.applications import score_against

router = APIRouter()

def clean_html(raw_html: str) -> str:
    """Removes HTML tags from description strings"""
    if not raw_html: return ""
    cleanr = re.compile('<.*?>')
    cleantext = re.sub(cleanr, ' ', raw_html)
    return ' '.join(cleantext.split())

SENIOR_TITLE = re.compile(r"\b(senior|sr|principal|lead|manager|director|head|architect|staff|vp|president|experienced|chief)\b")

def is_fresher_role(title: str) -> bool:
    """False for senior/management titles (whole words only, so "Headless" or "Leading" do not count)."""
    return bool(title) and not SENIOR_TITLE.search(title.lower())

# code from the country menu: (Himalayas country, Jobicy geo, words in a Remotive location that include it)
COUNTRIES = {
    "in": ("India", "india", "india|asia|apac|worldwide|anywhere"),
    "us": ("United States", "usa", "usa|us|united states|americas|north america|worldwide|anywhere"),
    "gb": ("United Kingdom", "uk", "uk|united kingdom|britain|europe|emea|worldwide|anywhere"),
    "au": ("Australia", "australia", "australia|apac|oceania|worldwide|anywhere"),
    "ca": ("Canada", "canada", "canada|americas|north america|worldwide|anywhere"),
}

def salary_range(lo, hi) -> str:
    return f"${lo} - ${hi}" if lo and hi else str(lo or hi or "")

async def fetch_live_jobs(skills: List[str], location: str = "in") -> List[dict]:
    search_skills = skills[:5]
    query = " ".join(search_skills) if search_skills else "developer"
    name, geo, words = COUNTRIES.get(location, COUNTRIES["in"])

    # (source, url, params, key of the job list in the answer, item -> our job fields)
    sources = [
        ("remotive", "https://remotive.com/api/remote-jobs", {"search": query, "limit": 30}, "jobs", lambda i: {
            "title": i.get("title"), "company": i.get("company_name"), "description": i.get("description"),
            "url": i.get("url"), "location": i.get("candidate_required_location"), "salary": i.get("salary")}),
        ("himalayas", "https://himalayas.app/jobs/api/search", {"q": query, "country": name}, "jobs", lambda i: {
            "title": i.get("title"), "company": i.get("companyName"), "description": i.get("description"),
            "url": i.get("applicationLink"), "location": ", ".join(i.get("locationRestrictions") or []) or "Worldwide",
            "salary": salary_range(i.get("minSalary"), i.get("maxSalary"))}),
        ("jobicy", "https://jobicy.com/api/v2/remote-jobs", {"tag": search_skills[0] if search_skills else "developer", "count": 30, "geo": geo}, "jobs", lambda i: {
            "title": i.get("jobTitle"), "company": i.get("companyName"), "description": i.get("jobDescription"),
            "url": i.get("url"), "location": i.get("jobGeo"), "salary": salary_range(i.get("annualSalaryMin"), i.get("annualSalaryMax"))}),
    ]
    app_id, app_key = os.getenv("ADZUNA_APP_ID"), os.getenv("ADZUNA_APP_KEY")
    if app_id and app_key:  # Adzuna is optional: skipped when the keys are not configured
        sources.insert(0, ("adzuna", f"https://api.adzuna.com/v1/api/jobs/{location}/search/1",
                           {"app_id": app_id, "app_key": app_key, "results_per_page": 30, "what": query, "content-type": "application/json"},
                           "results", lambda i: {
            "title": i.get("title"), "company": (i.get("company") or {}).get("display_name"), "description": i.get("description"),
            "url": i.get("redirect_url"), "location": (i.get("location") or {}).get("display_name"),
            "salary": salary_range(i.get("salary_min"), i.get("salary_max"))}))

    async def fetch(client, source, url, params, key, to_job) -> List[dict]:
        try:
            resp = await client.get(url, params=params)
            if resp.status_code != 200:
                return []
            jobs = []
            for item in resp.json().get(key, []):
                job = {k: str(v or "").strip() for k, v in to_job(item).items()}
                # Remotive has no country filter: keep its jobs only when they are open to the country.
                if is_fresher_role(job["title"]) and (source != "remotive" or re.search(rf"\b({words})\b", job["location"].lower())):
                    jobs.append({**job, "description": clean_html(job["description"]), "source": source})
            return jobs
        except Exception:  # one broken board must not stop the others
            return []

    async with httpx.AsyncClient(timeout=10) as client:
        found = await asyncio.gather(*(fetch(client, *s) for s in sources))
    results = [job for jobs in found for job in jobs]

    seen = set()
    deduped = []
    for r in results:
        key = (r["title"].lower(), r["company"].lower())
        if key not in seen:
            seen.add(key)
            # Only http(s) links: a javascript: URL from a job board would run code when clicked.
            if not r["url"].lower().startswith(("http://", "https://")):
                r["url"] = ""
            deduped.append(r)

    return deduped[:50]


def rank_live_jobs(jobs: List[dict], resume: dict) -> List[dict]:
    """Scores each job exactly as the tracker will once it is saved."""
    for job in jobs:
        m = score_against(resume, job.get("title", ""), job.get("description", ""))
        job["match_score"] = job["similarity_score"] = m["score"] if m else 0.0  # the UI reads either name
        job["matched_skills"], job["missing_skills"] = (m["matched_skills"], m["missing_skills"]) if m else ([], [])

    jobs.sort(key=lambda x: x.get("match_score", 0), reverse=True)
    return jobs


@router.get("/resumes/{resume_id}/live-jobs")
async def get_live_job_matches(resume_id: str, location: Literal["in", "us", "gb", "au", "ca"] = "in", limit: int = 20, user: dict = Depends(current_user)):
    resume = own_resume(resume_id, user)
    skills = resume.get("skills", [])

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
    ranked_jobs = await asyncio.to_thread(rank_live_jobs, raw_jobs, with_learned(resume, user))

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

