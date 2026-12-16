"""Weekly job email: new live jobs ranked against each opted-in candidate's resume.
Sent by ops/weekly-email.sh (cron, inside the backend container) so the already-loaded model is reused."""
import asyncio
import hmac
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from core import (APP_URL, applications_collection, current_user, email_configured, latest_resume, oid, send_email,
                  sign, users_collection, with_learned)
from routes.live_jobs import fetch_live_jobs, rank_live_jobs

router = APIRouter()
LOCAL_HOSTS = {"127.0.0.1", "::1"}  # nginx also refuses /api/internal/, so only the server itself can trigger a send
JOBS_PER_EMAIL = 5
MIN_SCORE = 30.0
REMEMBER_SENT = 200  # job links remembered per user so the same job is not emailed twice


class Preferences(BaseModel):
    weekly_email: bool


CONFIRM_RESEND = timedelta(hours=24)  # at most one confirmation email a day, so the site cannot be used to spam an address


def email_link(purpose: str, user_id: str) -> str:
    return f"{APP_URL}/api/email/{purpose}?u={user_id}&sig={sign(purpose, user_id)}"


def checked_user_id(purpose: str, u: str, sig: str):
    """The user id from a signed email link; 400 when the link was not made by us."""
    if not hmac.compare_digest(sig.encode(), sign(purpose, u).encode()):  # bytes: a str with non-ASCII raises TypeError
        raise HTTPException(status_code=400, detail="This link is not valid")
    return oid(u)


def page(text: str) -> str:
    return f"<!doctype html><meta name=viewport content='width=device-width'><div style='font-family:sans-serif;max-width:420px;margin:15vh auto;text-align:center'>{text}</div>"


def button_page(purpose: str, question: str, button: str, u: str, sig: str) -> str:
    # Email scanners open every link; acting only on the button's POST stops them from (un)subscribing people.
    return page(f"<p>{question}</p><form method=post action='/api/email/{purpose}'>"
                f"<input type=hidden name=u value='{u}'><input type=hidden name=sig value='{sig}'>"
                f"<button style='padding:10px 20px;font-size:16px'>{button}</button></form>")


@router.get("/users/me/preferences")
def get_preferences(user: dict = Depends(current_user)):
    return {"weekly_email": bool(user.get("weekly_email")), "pending": bool(user.get("weekly_confirm_sent_at")) and not user.get("weekly_email"),
            "email_available": email_configured()}


@router.put("/users/me/preferences")
def set_preferences(body: Preferences, user: dict = Depends(current_user)):
    """Turning the email on sends a confirmation link first (double opt-in): an address is only mailed once its owner agrees."""
    if not body.weekly_email:
        users_collection.update_one({"_id": oid(user["id"])}, {"$set": {"weekly_email": False}, "$unset": {"weekly_confirm_sent_at": ""}})
        return {"weekly_email": False, "pending": False, "email_available": email_configured()}
    if user.get("weekly_email"):
        return {"weekly_email": True, "pending": False, "email_available": True}
    if not email_configured():
        raise HTTPException(status_code=503, detail="Email is not set up on this server yet")
    last = user.get("weekly_confirm_sent_at")
    if not last or datetime.utcnow() - last > CONFIRM_RESEND:
        try:
            send_email(user["email"], "Confirm your weekly IntelliHire job email",
                       f"Hi {user.get('name') or 'there'},\n\nConfirm that you want new job matches by email every Monday:\n"
                       f"{email_link('confirm', user['id'])}\n\nIf you did not ask for this, ignore this email and nothing will be sent.")
        except Exception as e:
            print(f"Confirmation email failed: {e}")
            raise HTTPException(status_code=502, detail="Could not send the email, please try again shortly")
        users_collection.update_one({"_id": oid(user["id"])}, {"$set": {"weekly_confirm_sent_at": datetime.utcnow()}})
    return {"weekly_email": False, "pending": True, "email_available": True}


@router.get("/email/{purpose}", response_class=HTMLResponse)
def email_link_page(purpose: Literal["confirm", "unsubscribe"], u: str, sig: str):
    checked_user_id(purpose, u, sig)  # also proves u and sig are safe to put in the page
    if purpose == "confirm":
        return button_page(purpose, "Get new IntelliHire job matches by email every Monday?", "Yes, send them", u, sig)
    return button_page(purpose, "Stop the weekly IntelliHire job email?", "Unsubscribe", u, sig)


@router.post("/email/{purpose}", response_class=HTMLResponse)
def email_link_action(purpose: Literal["confirm", "unsubscribe"], u: str = Form(...), sig: str = Form(...)):
    on = purpose == "confirm"
    users_collection.update_one({"_id": checked_user_id(purpose, u, sig)}, {"$set": {"weekly_email": on}})
    return page("Done. You'll get new job matches every Monday." if on else "Done. You won't get the weekly job email any more.")


def digest_body(name: str, jobs: list, user_id: str) -> str:
    lines = [f"Hi {name or 'there'},", "", "New jobs that match your resume this week:", ""]
    for j in jobs:
        lines += [f"{round(j['match_score'])}% match - {j['title']} at {j['company'] or 'Unknown'} ({j['location'] or 'Remote'})",
                  f"   Matched: {', '.join(j['matched_skills'][:5]) or '-'}", f"   {j['url']}", ""]
    lines += [f"Save the ones you like to your tracker: {APP_URL}/candidate", "",
              f"Stop these emails: {email_link('unsubscribe', user_id)}"]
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
    ranked = await asyncio.to_thread(rank_live_jobs, jobs, with_learned(resume, user))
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
