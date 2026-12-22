import asyncio
import html
import os
import re
from datetime import datetime
from itertools import zip_longest
from typing import List, Literal

import httpx
from fastapi import APIRouter, Depends

from core import current_user, note_failure, own_resume, resumes_collection, with_learned
from nlp import SOFT_SKILLS
from routes.applications import score_against

router = APIRouter()

TAG = re.compile(r"</?[a-zA-Z!][^>]*>")  # not "<5 years"

def clean_html(text: str) -> str:
    """Plain text from a job board's HTML: no tags, and "&amp;" back to "&"."""
    for _ in range(2):  # some boards escape twice: "Zone &amp;#038; Co"
        text = html.unescape(TAG.sub(" ", text))
    return " ".join(TAG.sub(" ", text).split())

SENIOR_TITLE = re.compile(r"\b(senior|sr|principal|lead|manager|director|head|architect|staff|vp|president|experienced|chief)\b")
# "5-8 Years Exp", "7+ years": a range or minimum of 3+ years. Not the end of a range, so "0-3 years" stays.
YEARS_ASKED = re.compile(r"(?<![\d-])([3-9]|[1-9]\d)\s*\+?\s*(-\s*\d+\s*)?(years?|yrs)\b")

def is_fresher_role(title: str) -> bool:
    """False for senior/management titles (whole words only, so "Headless" or "Leading" do not count)."""
    return bool(title) and not SENIOR_TITLE.search(title.lower()) and not YEARS_ASKED.search(title.lower())

# code from the country menu: (Himalayas country, Jobicy geo, the currency Adzuna pays in there)
COUNTRIES = {"in": ("India", "india", "INR"), "us": ("United States", "usa", "USD"), "gb": ("United Kingdom", "uk", "GBP"),
             "au": ("Australia", "australia", "AUD"), "ca": ("Canada", "canada", "CAD")}
MIN_SCORE = 20.0  # below this a job shares almost nothing with the resume
REFRESH_COOLDOWN = 600  # seconds before "Search again" asks the job boards again
CACHE_VERSION = 7  # bump when the search or the scoring changes, so saved results from the old ones are not shown

def salary_range(lo, hi, currency) -> str:
    """"EUR 50000 - 60000" in the board's own currency: boards list euros and rupees too, not only dollars."""
    amount = f"{lo} - {hi}" if lo and hi else str(lo or hi or "")
    return f"{currency} {amount}" if amount and currency else amount

def place_list(places) -> str:
    """At most 3 places: Himalayas can list 50 countries for one job."""
    places = places or []
    return ", ".join(places[:3]) + (f" +{len(places) - 3} more" if len(places) > 3 else "") or "Worldwide"

POOR_SEARCH_WORDS = {"c", "oop", "data structures", "algorithms"}  # skills, but no board lists jobs under them

def search_skills(resume: dict) -> List[str]:
    """The resume's 3 strongest technical skills. Each is searched on its own: boards want every word of a query."""
    strength = resume.get("skill_strength") or {}
    tech = [s for s in resume.get("skills", []) if s not in SOFT_SKILLS and s not in POOR_SEARCH_WORDS]
    return sorted(tech, key=lambda s: (-strength.get(s, 0), s))[:3]

async def fetch_live_jobs(skills: List[str], location: str = "in") -> List[dict]:
    name, geo, adzuna_currency = COUNTRIES.get(location, COUNTRIES["in"])
    app_id, app_key = os.getenv("ADZUNA_APP_ID"), os.getenv("ADZUNA_APP_KEY")

    def sources(q: str) -> list:
        """(source, url, params, key of the job list in the answer, item -> our job fields) for one search word."""
        found = [
            ("himalayas", "https://himalayas.app/jobs/api/search", {"q": q, "country": name}, "jobs", lambda i: {
                "title": i.get("title"), "company": i.get("companyName"), "description": i.get("description"),
                "url": i.get("applicationLink"), "location": place_list(i.get("locationRestrictions")),
                "salary": salary_range(i.get("minSalary"), i.get("maxSalary"), i.get("currency"))}),
            ("jobicy", "https://jobicy.com/api/v2/remote-jobs", {"tag": q, "count": 30, "geo": geo}, "jobs", lambda i: {
                "title": i.get("jobTitle"), "company": i.get("companyName"), "description": i.get("jobDescription"),
                "url": i.get("url"), "location": i.get("jobGeo"), "salary": salary_range(i.get("annualSalaryMin"), i.get("annualSalaryMax"), i.get("salaryCurrency"))}),
        ]
        if app_id and app_key:  # Adzuna is optional: skipped when the keys are not configured
            found.append(("adzuna", f"https://api.adzuna.com/v1/api/jobs/{location}/search/1",
                          {"app_id": app_id, "app_key": app_key, "results_per_page": 30, "what": q, "content-type": "application/json"},
                          "results", lambda i: {
                "title": i.get("title"), "company": (i.get("company") or {}).get("display_name"), "description": i.get("description"),
                "url": i.get("redirect_url"), "location": (i.get("location") or {}).get("display_name"),
                "salary": salary_range(i.get("salary_min"), i.get("salary_max"), adzuna_currency)}))
        return found

    async def fetch(client, source, url, params, key, to_job) -> List[dict]:
        try:
            resp = await client.get(url, params=params)
            if resp.status_code != 200:
                note_failure(source, f"HTTP {resp.status_code}")
                return []
            jobs = []
            for item in resp.json().get(key, []):
                texts = {k: str(v or "").encode(errors="ignore").decode() for k, v in to_job(item).items()}  # half an emoji cannot be saved
                job = {k: v.strip() if k == "url" else clean_html(v) for k, v in texts.items()}
                if is_fresher_role(job["title"]):
                    jobs.append({**job, "source": source})
            return jobs
        except Exception as e:  # one broken board must not stop the others
            note_failure(source, e)
            return []

    async with httpx.AsyncClient(timeout=10) as client:
        found = await asyncio.gather(*(fetch(client, *s) for q in (skills[:3] or ["developer"]) for s in sources(q)))
    # Take from every board and skill in turn, so the cap below does not keep only the first search's jobs.
    results = [job for batch in zip_longest(*found) for job in batch if job]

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
    """Scores each job exactly as the tracker will once it is saved; drops jobs that barely match."""
    for job in jobs:
        m = score_against(resume, job.get("title", ""), job.get("description", ""))
        job["match_score"] = job["similarity_score"] = m["score"] if m else 0.0  # the UI reads either name
        job["matched_skills"], job["missing_skills"] = (m["matched_skills"], m["missing_skills"]) if m else ([], [])

    return sorted((j for j in jobs if j["match_score"] >= MIN_SCORE), key=lambda x: x["match_score"], reverse=True)


@router.get("/resumes/{resume_id}/live-jobs")
async def get_live_job_matches(resume_id: str, location: Literal["in", "us", "gb", "au", "ca"] = "in", limit: int = 20, refresh: bool = False, user: dict = Depends(current_user)):
    resume = own_resume(resume_id, user)
    cache = resume.get("live_job_cache")
    if cache and cache.get("location") == location and cache.get("v") == CACHE_VERSION and "cached_at" in cache:
        age = (datetime.utcnow() - cache["cached_at"]).total_seconds()
        # each search makes up to 9 calls to the job boards; "Search again" within minutes would only get us blocked
        if age < (REFRESH_COOLDOWN if refresh else 7200):
            jobs = cache.get("jobs", [])
            return {
                "resume_id": resume_id,
                "total_found": len(jobs),
                "jobs": jobs[:limit],
                "sources_used": list(set(j.get("source") for j in jobs)),
                "cached": True
            }

    raw_jobs = await fetch_live_jobs(search_skills(resume), location)
    # Ranking runs the embedding model: keep it off the event loop.
    ranked_jobs = await asyncio.to_thread(rank_live_jobs, raw_jobs, with_learned(resume, user))

    resumes_collection.update_one(
        {"_id": resume["_id"]},
        {"$set": {"live_job_cache": {"jobs": ranked_jobs, "location": location, "v": CACHE_VERSION, "cached_at": datetime.utcnow()}}}
    )

    return {
        "resume_id": resume_id,
        "total_found": len(ranked_jobs),
        "jobs": ranked_jobs[:limit],
        "sources_used": list(set(j.get("source") for j in ranked_jobs)),
        "cached": False
    }

