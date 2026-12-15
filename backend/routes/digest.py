"""Weekly job email: new live jobs ranked against each opted-in candidate's resume.
Sent by ops/weekly-email.sh (cron, inside the backend container) so the already-loaded model is reused."""
import asyncio
import hmac
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from core import (APP_URL, applications_collection, current_user, email_configured, latest_resume, oid, send_email,
                  sign, users_collection)
from routes.live_jobs import fetch_live_jobs, rank_live_jobs

router = APIRouter()
LOCAL_HOSTS = {"127.0.0.1", "::1"}  # nginx also refuses /api/internal/, so only the server itself can trigger a send
JOBS_PER_EMAIL = 5
MIN_SCORE = 30.0
REMEMBER_SENT = 200  # job links remembered per user so the same job is not emailed twice


class Preferences(BaseModel):
    weekly_email: bool


@router.get("/users/me/preferences")
def get_preferences(user: dict = Depends(current_user)):
    return {"weekly_email": bool(user.get("weekly_email")), "email_available": email_configured()}


@router.put("/users/me/preferences")
def set_preferences(body: Preferences, user: dict = Depends(current_user)):
    users_collection.update_one({"_id": oid(user["id"])}, {"$set": {"weekly_email": body.weekly_email}})
    return {"weekly_email": body.weekly_email, "email_available": email_configured()}


def unsubscribe_link(user_id: str) -> str:
    return f"{APP_URL}/api/unsubscribe?u={user_id}&sig={sign('unsubscribe', user_id)}"


@router.get("/unsubscribe", response_class=HTMLResponse)
def unsubscribe(u: str, sig: str):
    """One-click unsubscribe from the email link; no login needed, the signature proves the link is ours."""
    if not hmac.compare_digest(sig, sign("unsubscribe", u)):
        raise HTTPException(status_code=400, detail="This unsubscribe link is not valid")
    users_collection.update_one({"_id": oid(u)}, {"$set": {"weekly_email": False}})
    return "<p style='font-family:sans-serif'>You will no longer get the weekly IntelliHire job email.</p>"


def digest_body(name: str, jobs: list, user_id: str) -> str:
    lines = [f"Hi {name or 'there'},", "", "New jobs that match your resume this week:", ""]
    for j in jobs:
        lines += [f"{round(j['match_score'])}% match - {j['title']} at {j['company'] or 'Unknown'} ({j['location'] or 'Remote'})",
                  f"   Matched: {', '.join(j['matched_skills'][:5]) or '-'}", f"   {j['url']}", ""]
    lines += [f"Save the ones you like to your tracker: {APP_URL}/candidate", "",
              f"Stop these emails: {unsubscribe_link(user_id)}"]
    return "\n".join(lines)


async def digest_for(user: dict) -> bool:
    """Emails one user their new top matches; False when there is nothing new worth sending."""
    uid = str(user["_id"])
    resume = latest_resume(uid)
    if not resume:
        return False
    skills = resume.get("skills", [])
    location = (resume.get("live_job_cache") or {}).get("location", "in")
    seen = set(user.get("digest_sent_urls", []))
    seen |= {a["url"] for a in applications_collection.find({"user_id": uid, "url": {"$ne": None}}, {"url": 1})}
    jobs = [j for j in await fetch_live_jobs(skills, location) if j["url"] and j["url"] not in seen]
    ranked = await asyncio.to_thread(rank_live_jobs, jobs, resume.get("extracted_text", ""), skills)
    top = [j for j in ranked if j["match_score"] >= MIN_SCORE][:JOBS_PER_EMAIL]
    if not top:
        return False
    await asyncio.to_thread(send_email, user["email"], f"{len(top)} new job matches for you", digest_body(user.get("name"), top, uid))
    users_collection.update_one({"_id": user["_id"]}, {
        "$push": {"digest_sent_urls": {"$each": [j["url"] for j in top], "$slice": -REMEMBER_SENT}},
        "$set": {"digest_sent_at": datetime.utcnow()},
    })
    return True


@router.post("/internal/weekly-digest")
async def weekly_digest(request: Request):
    if request.client is None or request.client.host not in LOCAL_HOSTS:
        raise HTTPException(status_code=404)
    if not email_configured():
        return {"sent": 0, "skipped": "email is not configured"}
    sent, failed = 0, 0
    # shortcut: one user at a time in one request; move to a queue past a few hundred opted-in users.
    for user in users_collection.find({"role": "candidate", "weekly_email": True}):
        try:
            sent += await digest_for(user)
        except Exception as e:  # one bad address or feed must not stop everyone else's email
            failed += 1
            print(f"Weekly digest failed for {user['_id']}: {e}")
    return {"sent": sent, "failed": failed}
