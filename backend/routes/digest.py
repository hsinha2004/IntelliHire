"""Weekly job email: new live jobs ranked against each opted-in candidate's resume.
Sent by ops/weekly-email.sh (cron, inside the backend container) so the already-loaded model is reused."""
import asyncio
import hmac
import os
from collections import Counter
from datetime import datetime, timedelta
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from core import (APP_URL, applications_collection, current_user, email_configured, failures_collection, latest_resume,
                  oid, send_email, sign, users_collection, with_learned)
from routes.live_jobs import fetch_live_jobs, rank_live_jobs, search_skills

router = APIRouter()
LOCAL_HOSTS = {"127.0.0.1", "::1"}  # nginx also refuses /api/internal/, so only the server itself can trigger a send
JOBS_PER_EMAIL = 5
MIN_SCORE = 30.0
REMEMBER_SENT = 200  # job links remembered per user so the same job is not emailed twice
FOLLOW_UP_AFTER = timedelta(days=7)  # an application with no news this long is worth a follow-up
STOP_REMINDING_AFTER = timedelta(days=30)  # by then it is unlikely to move, so the weekly reminder stops


class Preferences(BaseModel):  # only the fields sent are changed
    weekly_email: Optional[bool] = None
    application_emails: Optional[bool] = None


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
    return page(f"<p>{question}</p><form method=post action='/api/email/{purpose}?u={u}&amp;sig={sig}'>"
                f"<button style='padding:10px 20px;font-size:16px'>{button}</button></form>")


def notify_applicant(user_id: str, subject: str, text: str, automatic: bool = True):
    """Emails a candidate about an application on IntelliHire. Automatic updates respect the opt-out and never
    raise, so a status change cannot fail on email; a recruiter's own message always goes and raises on failure."""
    user = users_collection.find_one({"_id": ObjectId(user_id)}, {"email": 1, "name": 1, "application_emails": 1}) \
        if ObjectId.is_valid(user_id) else None
    if not user or (automatic and user.get("application_emails") is False):
        return
    subject = " ".join(subject.split())  # recruiter text in a header: a line break would break the email
    body = f"Hi {user.get('name') or 'there'},\n\n{text}\n\nSee your applications: {APP_URL}/candidate"
    if automatic:
        body += f"\n\nStop these emails: {email_link('updates_off', user_id)}"
    if not email_configured():
        # shortcut: local servers have no email, so it goes to the server log; production sets SMTP_HOST.
        print(f"Email is not set up. Email to {user['email']}: {subject}\n{body}")
        return
    try:
        send_email(user["email"], subject, body)
    except Exception as e:
        print(f"Application email failed: {e}")
        if not automatic:
            raise


@router.get("/users/me/preferences")
def get_preferences(user: dict = Depends(current_user)):
    return {"weekly_email": bool(user.get("weekly_email")), "pending": bool(user.get("weekly_confirm_sent_at")) and not user.get("weekly_email"),
            "application_emails": user.get("application_emails") is not False, "email_available": email_configured()}


@router.put("/users/me/preferences")
def set_preferences(body: Preferences, user: dict = Depends(current_user)):
    """Turning the weekly email on sends a confirmation link first (double opt-in): an address is only mailed once its
    owner agrees. Application emails are about something the candidate did on the site, so they start on."""
    me = {"_id": oid(user["id"])}
    if body.application_emails is not None:
        users_collection.update_one(me, {"$set": {"application_emails": body.application_emails}})
    if body.weekly_email is False:
        users_collection.update_one(me, {"$set": {"weekly_email": False}, "$unset": {"weekly_confirm_sent_at": ""}})
    elif body.weekly_email and not user.get("weekly_email"):
        if not email_configured():
            raise HTTPException(status_code=503, detail="Email is not set up on this server yet")
        last = user.get("weekly_confirm_sent_at")
        if not last or datetime.utcnow() - last > CONFIRM_RESEND:
            try:
                send_email(user["email"], "Confirm your weekly IntelliHire job email",
                           f"Hi {user.get('name') or 'there'},\n\nConfirm that you want new job matches by email every Monday.\n\n"
                           f"Yes, send them: {email_link('confirm', user['id'])}\n\nIf you did not ask for this, ignore this email and nothing will be sent.")
            except Exception as e:
                print(f"Confirmation email failed: {e}")
                raise HTTPException(status_code=502, detail="Could not send the email, please try again shortly")
            users_collection.update_one(me, {"$set": {"weekly_confirm_sent_at": datetime.utcnow()}})
    return get_preferences(users_collection.find_one(me))


@router.get("/email/{purpose}", response_class=HTMLResponse)
def email_link_page(purpose: Literal["confirm", "unsubscribe", "updates_off"], u: str, sig: str):
    checked_user_id(purpose, u, sig)  # also proves u and sig are safe to put in the page
    if purpose == "confirm":
        return button_page(purpose, "Get new IntelliHire job matches by email every Monday?", "Yes, send them", u, sig)
    if purpose == "updates_off":
        return button_page(purpose, "Stop emails about your applications? Recruiters' own messages still reach you.", "Stop them", u, sig)
    return button_page(purpose, "Stop the weekly IntelliHire job email?", "Unsubscribe", u, sig)


@router.post("/email/{purpose}", response_class=HTMLResponse)
def email_link_action(purpose: Literal["confirm", "unsubscribe", "updates_off"], u: str, sig: str):
    """The page's button, or the mail app's own Unsubscribe button: that one posts straight to the link (RFC 8058)."""
    if purpose == "updates_off":
        users_collection.update_one({"_id": checked_user_id(purpose, u, sig)}, {"$set": {"application_emails": False}})
        return page("Done. You won't get emails about your applications. Turn them back on from your account page.")
    on = purpose == "confirm"
    users_collection.update_one({"_id": checked_user_id(purpose, u, sig)}, {"$set": {"weekly_email": on}})
    return page("Done. You'll get new job matches every Monday." if on else "Done. You won't get the weekly job email any more.")


def waiting_applications(user_id: str, now: datetime) -> list:
    """(title, company, days) of jobs still at Applied after FOLLOW_UP_AFTER, newest first. Not jobs posted here:
    their recruiters cannot be written to, and their stage moves when the recruiter decides."""
    waiting = []
    for a in applications_collection.find({"user_id": user_id, "status": "applied", "job_id": None},
                                          {"title": 1, "company": 1, "status_history": 1, "updated_at": 1}):
        since = (a.get("status_history") or [{}])[-1].get("at") or a["updated_at"]  # when it reached Applied
        if FOLLOW_UP_AFTER <= now - since <= STOP_REMINDING_AFTER:
            waiting.append((a["title"], a["company"], (now - since).days))
    return sorted(waiting, key=lambda w: w[2])


def digest_body(name: str, jobs: list, user_id: str, waiting: list = ()) -> str:
    lines = [f"Hi {name or 'there'},", ""]
    if jobs:
        lines += ["New jobs that match your resume this week:", ""]
    for j in jobs:
        lines += [f"{round(j['match_score'])}% match: {j['title']} at {j['company'] or 'Unknown'} ({j['location'] or 'Remote'})",
                  f"Matched: {', '.join(j['matched_skills'][:5]) or 'none'}", f"View the job: {j['url']}", ""]
    if waiting:
        lines += ["No news yet on these applications. A short, polite follow-up often gets a reply:", ""]
        lines += [f"- {title} at {company}: applied {days} days ago" for title, company, days in waiting] + [""]
    lines += [f"Open your tracker: {APP_URL}/candidate", "",
              f"Stop these emails: {email_link('unsubscribe', user_id)}"]
    return "\n".join(lines)


async def digest_for(user: dict) -> bool:
    """Emails one user their new top matches; False when there is nothing new worth sending."""
    uid = str(user["_id"])
    resume = latest_resume(uid)
    if not resume:
        return False
    location = (resume.get("live_job_cache") or {}).get("location", "in")
    seen = set(user.get("digest_sent_urls", []))
    seen |= {a["url"] for a in applications_collection.find({"user_id": uid, "url": {"$ne": None}}, {"url": 1})}
    jobs = [j for j in await fetch_live_jobs(search_skills(resume), location) if j["url"] and j["url"] not in seen]
    ranked = await asyncio.to_thread(rank_live_jobs, jobs, with_learned(resume, user))
    top = [j for j in ranked if j["match_score"] >= MIN_SCORE][:JOBS_PER_EMAIL]
    waiting = waiting_applications(uid, datetime.utcnow())
    if not top and not waiting:
        return False
    subject = f"{len(top)} new job matches for you" if top else \
        f"Time to follow up on {len(waiting)} application{'s' if len(waiting) > 1 else ''}"
    await asyncio.to_thread(send_email, user["email"], subject, digest_body(user.get("name"), top, uid, waiting))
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
    failures = failures_this_week()
    owner = os.getenv("OWNER_EMAIL")
    if owner:
        try:
            send_email(owner, "IntelliHire weekly health", owner_summary(sent, failed, failures))
        except Exception as e:
            print(f"Owner summary failed: {e}")
    return {"sent": sent, "failed": failed, "failures": failures}


def failures_this_week() -> dict:
    """Failed outside calls per source over the last 7 days, e.g. {"gemini": 3}."""
    since = datetime.utcnow() - timedelta(days=7)
    counts = Counter()
    for f in failures_collection.find({"created_at": {"$gte": since}}, {"source": 1, "count": 1}):
        counts[f["source"]] += f["count"]
    return dict(counts)


def owner_summary(sent: int, failed: int, failures: dict) -> str:
    lines = [f"Weekly job emails: {sent} sent, {failed} failed.", "", "Failed outside calls in the last 7 days:"]
    lines += [f"- {source}: {n}" for source, n in sorted(failures.items())] or ["- none"]
    last = failures_collection.find_one(sort=[("created_at", -1)])
    if last:
        lines += ["", f"Latest: {last['source']} on {last['_id'].split(':')[-1]}: {last.get('last_error', '')}"]
    return "\n".join(lines)
