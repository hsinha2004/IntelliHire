"""Emails about jobs and applications: the weekly job email for opted-in candidates, the recruiters' summary, and the
single emails when something happens. ops/weekly-email.sh (cron, inside the backend container) sends the regular ones."""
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

from core import (APP_URL, active_resume, applications_collection, board_row, current_user, daily_caps, email_configured,
                  failures_collection, jobs_collection, messages_collection, oid, resumes_collection, send_email, sign,
                  users_collection, with_learned)
from routes.applications import sync_portal_stages
from routes.live_jobs import fetch_live_jobs, rank_live_jobs, search_skills

router = APIRouter()
LOCAL_HOSTS = {"127.0.0.1", "::1"}  # nginx also refuses /api/internal/, so only the server itself can trigger a send
JOBS_PER_EMAIL = 5
MIN_SCORE = 30.0
REMEMBER_SENT = 200  # job links remembered per user so the same job is not emailed twice
FOLLOW_UP_AFTER = timedelta(days=7)  # an application with no news this long is worth a follow-up
STOP_REMINDING_AFTER = timedelta(days=30)  # by then it is unlikely to move, so the weekly reminder stops


# The only regular email to recruiters, on the days they choose: one email per applicant would flood them on a popular job.
Schedule = Literal["daily", "twice_weekly", "weekly", "biweekly", "off"]
SUMMARY_DAYS = {"daily": range(7), "twice_weekly": (0, 3), "weekly": (0,), "biweekly": (0,), "off": ()}  # weekdays; 0 is Monday
DEFAULT_SUMMARY = "twice_weekly"
SUMMARY_JOBS = 10
# From the morning run to the end of the next day in India, so everyone hears about an interview the day before it.
REMIND_BEFORE = timedelta(hours=40)
INDIA = timedelta(hours=5, minutes=30)  # shortcut: times in emails are India time and say so; ask for a time zone once users abroad track interviews


class Preferences(BaseModel):  # only the fields sent are changed
    weekly_email: Optional[bool] = None
    application_emails: Optional[bool] = None  # candidates
    summary_email: Optional[Schedule] = None  # recruiters


# So the site cannot be used to spam an address, also by turning the switch on and off
CONFIRM_RESEND = timedelta(hours=24)
CONFIRMS_PER_DAY = 3


def email_link(purpose: str, user_id: str) -> str:
    return f"{APP_URL}/api/email/{purpose}?u={user_id}&sig={sign(purpose, user_id)}"


def checked_user_id(purpose: str, u: str, sig: str):
    """The user id from a signed email link; 400 when the link was not made by us."""
    if not hmac.compare_digest(sig.encode(), sign(purpose, u).encode()):  # bytes: a str with non-ASCII raises TypeError
        raise HTTPException(status_code=400, detail="This link is not valid")
    return oid(u)


# What each signed link in an email asks, its button, what it changes on the account, and the answer.
EMAIL_LINKS = {
    "confirm": ("Get new IntelliHire job matches by email every Monday?", "Yes, send them", {"weekly_email": True},
                "Done. You'll get new job matches every Monday."),
    "unsubscribe": ("Stop the weekly IntelliHire job email?", "Unsubscribe", {"weekly_email": False},
                    "Done. You won't get the weekly job email any more."),
    "updates_off": ("Stop emails about your applications? Recruiters' own messages still reach you.", "Stop them",
                    {"application_emails": False},
                    "Done. You won't get emails about your applications. Turn them back on from your account page."),
    "summary_off": ("Stop the regular summary of your jobs?", "Stop it", {"summary_email": "off"},
                    "Done. You won't get the summary any more. Turn it back on from your account page."),
}
EmailLink = Literal["confirm", "unsubscribe", "updates_off", "summary_off"]


def page(text: str) -> str:
    return f"<!doctype html><meta name=viewport content='width=device-width'><div style='font-family:sans-serif;max-width:420px;margin:15vh auto;text-align:center'>{text}</div>"


def button_page(purpose: str, question: str, button: str, u: str, sig: str) -> str:
    # Email scanners open every link; acting only on the button's POST stops them from (un)subscribing people.
    return page(f"<p>{question}</p><form method=post action='/api/email/{purpose}?u={u}&amp;sig={sig}'>"
                f"<button style='padding:10px 20px;font-size:16px'>{button}</button></form>")


def one_line(text: str) -> str:
    """Names and titles people typed: a line break in one could add a line, or a header, to an email."""
    return " ".join((text or "").split())


def greeting(user: dict) -> str:
    name = one_line(user.get("name")) or "there"
    first = name.split()[0]
    return f"Hi {first if len(first) > 2 else name},"  # the whole name when it starts with an initial, as in "K. Ravi"


def job_row(job: dict, status: str, *details: str) -> str:
    return board_row(job["title"], ", ".join(filter(None, [job["company"], job.get("location")])), status, *details)


def notify(user_id: str, subject: str, text: str, automatic: bool = True, button: str = "Open your applications") -> bool:
    """Emails a candidate about their application. Automatic updates respect the opt-out; a recruiter's own message always
    goes. Never raises, so applying or a status change cannot fail on email: False means it could not be sent."""
    user = users_collection.find_one({"_id": ObjectId(user_id)}, {"email": 1, "name": 1, "application_emails": 1}) \
        if ObjectId.is_valid(user_id) else None
    if not user or (automatic and user.get("application_emails") is False):
        return True
    subject = one_line(subject)
    body = f"{greeting(user)}\n\n{text}\n\n{button}: {APP_URL}/candidate#tracker"
    if automatic:
        body += f"\n\nStop these emails: {email_link('updates_off', user_id)}"
    if not email_configured():
        # shortcut: local servers have no email, so it goes to the server log; production sets SMTP_HOST.
        print(f"Email is not set up. Email to {user['email']}: {subject}\n{body}")
        return True
    try:
        send_email(user["email"], subject, body)
        return True
    except Exception as e:
        print(f"Application email failed: {e}")
        return False


@router.get("/users/me/preferences")
def get_preferences(user: dict = Depends(current_user)):
    return {"weekly_email": bool(user.get("weekly_email")), "pending": bool(user.get("weekly_confirm_sent_at")) and not user.get("weekly_email"),
            "application_emails": user.get("application_emails") is not False,
            "summary_email": user.get("summary_email", DEFAULT_SUMMARY), "email_available": email_configured()}


@router.put("/users/me/preferences")
def set_preferences(body: Preferences, user: dict = Depends(current_user)):
    """Turning the weekly email on sends a confirmation link first (double opt-in): an address is only mailed once its
    owner agrees. Emails about applications and a recruiter's own jobs follow something done on the site, so they start on."""
    me = {"_id": oid(user["id"])}
    changed = body.model_dump(include={"application_emails", "summary_email"}, exclude_none=True)
    if changed:
        users_collection.update_one(me, {"$set": changed})
    if body.weekly_email is False:
        users_collection.update_one(me, {"$set": {"weekly_email": False}, "$unset": {"weekly_confirm_sent_at": ""}})
    elif body.weekly_email and not user.get("weekly_email"):
        if not email_configured():
            raise HTTPException(status_code=503, detail="Email is not set up on this server yet")
        last = user.get("weekly_confirm_sent_at")
        if not last or datetime.utcnow() - last > CONFIRM_RESEND:
            with daily_caps([(f"confirm:{user['id']}", CONFIRMS_PER_DAY, "We already sent you this email today. Look in your spam folder, or try again tomorrow.")]):
                try:
                    send_email(user["email"], "Confirm your weekly IntelliHire job email",
                               f"{greeting(user)}\n\nYou asked for a weekly email with new jobs that match your resume. It goes out on Mondays.\n\n"
                               f"Yes, send it: {email_link('confirm', user['id'])}\n\nIf you didn't ask for this, ignore this email. Nothing will be sent.")
                except Exception as e:
                    print(f"Confirmation email failed: {e}")
                    raise HTTPException(status_code=502, detail="Could not send the email, please try again shortly")
            users_collection.update_one(me, {"$set": {"weekly_confirm_sent_at": datetime.utcnow()}})
    return get_preferences(users_collection.find_one(me))


@router.get("/email/{purpose}", response_class=HTMLResponse)
def email_link_page(purpose: EmailLink, u: str, sig: str):
    checked_user_id(purpose, u, sig)  # also proves u and sig are safe to put in the page
    question, button, _, _ = EMAIL_LINKS[purpose]
    return button_page(purpose, question, button, u, sig)


@router.post("/email/{purpose}", response_class=HTMLResponse)
def email_link_action(purpose: EmailLink, u: str, sig: str):
    """The page's button, or the mail app's own Unsubscribe button: that one posts straight to the link (RFC 8058)."""
    _, _, change, done = EMAIL_LINKS[purpose]
    # answered now, so the account page must not say "check your inbox" any more
    settled = {"$unset": {"weekly_confirm_sent_at": ""}} if "weekly_email" in change else {}
    users_collection.update_one({"_id": checked_user_id(purpose, u, sig)}, {"$set": change, **settled})
    return page(done)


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


def digest_body(user: dict, jobs: list, user_id: str, waiting: list = ()) -> str:
    parts = [greeting(user)]
    if jobs:
        parts += ["These open jobs match your resume best. We haven't sent you them before."]
        parts += [board_row(j["title"], f"{j['company'] or 'Company not named'}, {j['location'] or 'Remote'}",
                            f"{round(j['similarity_score'])}% match", f"You have {', '.join(j['matched_skills'][:5])}" if j["matched_skills"] else "")
                  + f"\nRead it on: {j['url']}" for j in jobs]
    if waiting:
        parts += ["These applications have had no news for a week or more. A short, polite message to the company is fine now."]
        parts += [board_row(title, company, f"{days} days") for title, company, days in waiting]
    parts += [f"Open your tracker: {APP_URL}/candidate", f"Stop these emails: {email_link('unsubscribe', user_id)}"]
    return "\n\n".join(parts)


async def digest_for(user: dict) -> bool:
    """Emails one user their new top matches; False when there is nothing new worth sending."""
    uid = str(user["_id"])
    resume = active_resume(uid)
    if not resume:
        return False
    # the country they last searched in; on the account since 23 December 2026, before that only with the resume
    location = user.get("market") or (resume.get("live_job_cache") or {}).get("location", "in")
    seen = set(user.get("digest_sent_urls", []))
    seen |= {a["url"] for a in applications_collection.find({"user_id": uid, "url": {"$ne": None}}, {"url": 1})}
    waiting = waiting_applications(uid, datetime.utcnow())
    try:
        found = await fetch_live_jobs(search_skills(resume), location)
    except HTTPException:  # no job board answers: the reminder to follow up can still go
        if not waiting:
            raise
        found = []
    jobs = [j for j in found if j["url"] and j["url"] not in seen]
    ranked = await asyncio.to_thread(rank_live_jobs, jobs, with_learned(resume, user))
    top = [j for j in ranked if j["similarity_score"] >= MIN_SCORE][:JOBS_PER_EMAIL]
    if not top and not waiting:
        return False
    subject = f"{len(top)} new job match{'es' if len(top) > 1 else ''} for you" if top else \
        f"Time to follow up on {len(waiting)} application{'s' if len(waiting) > 1 else ''}"
    await asyncio.to_thread(send_email, user["email"], subject, digest_body(user, top, uid, waiting))
    users_collection.update_one({"_id": user["_id"]}, {
        "$push": {"digest_sent_urls": {"$each": [j["url"] for j in top], "$slice": -REMEMBER_SENT}},
        "$set": {"digest_sent_at": datetime.utcnow()},
    })
    return True


def recruiter_counts(recruiter_id: str, since: datetime) -> list:
    """(job, counts) for each of the recruiter's jobs someone applied to, the ones with news first. CVs the recruiter
    added are left out: nobody applied."""
    jobs = {str(j["_id"]): (j, Counter()) for j in jobs_collection.find({"recruiter_id": recruiter_id}, {"title": 1, "company": 1, "location": 1})}
    for m in messages_collection.find({"job_id": {"$in": list(jobs)}, "from": "candidate", "read": False}, {"job_id": 1}):
        jobs[m["job_id"]][1]["replies"] += 1
    for r in resumes_collection.find({"applied_jobs": {"$in": list(jobs)}}, {"applied_jobs": 1, "application_status": 1, "applied_at": 1}):
        for job_id in jobs.keys() & set(r["applied_jobs"]):
            counts = jobs[job_id][1]
            counts["applied"] += 1
            counts[r.get("application_status", {}).get(job_id, "pending")] += 1
            counts["new"] += r.get("applied_at", {}).get(job_id, datetime.min) > since
    return sorted((j for j in jobs.values() if j[1]), key=lambda j: (-j[1]["new"], -j[1]["replies"], -j[1]["pending"]))


def summary_for(user: dict, now: datetime) -> bool:
    """Emails one recruiter the counts for their jobs. Sent when someone new applied or replied, and on Mondays also while
    somebody waits for an answer; False when there is nothing to say."""
    uid, last = str(user["_id"]), user.get("summary_sent_at")
    if last and now - last < timedelta(days=12 if user.get("summary_email") == "biweekly" else 0.5):
        return False  # not two weeks yet, or the cron line ran twice
    since = last or now - timedelta(days=7)
    jobs = recruiter_counts(uid, since)
    new, waiting, replies = (sum(c[k] for _, c in jobs) for k in ("new", "pending", "replies"))
    if not new and not replies and not (waiting and now.weekday() == 0):
        return False
    people = lambda n: f"{n} {'person' if n == 1 else 'people'}"
    reply = lambda n: f"{n} unread {'reply' if n == 1 else 'replies'}"
    parts = [greeting(user), f"{people(new) if new else 'Nobody new'} applied to your jobs since {since.day} {since:%B}. "
                             f"{people(waiting).capitalize()} {'is' if waiting == 1 else 'are'} waiting for your answer."
                             + (f" You have {reply(replies)} from applicants, on your dashboard." if replies else "")]
    parts += [job_row(job, f"{c['new']} new", f"{c['applied']} applied, {c['pending']} waiting, {c['shortlisted']} shortlisted, "
                      f"{c['accepted']} accepted, {c['rejected']} rejected", reply(c["replies"]) if c["replies"] else "")
              for job, c in jobs[:SUMMARY_JOBS]]
    if len(jobs) > SUMMARY_JOBS:
        parts += [f"{len(jobs) - SUMMARY_JOBS} more of your jobs are on the site."]
    parts += [f"Open your jobs: {APP_URL}/recruiter", f"Stop these emails: {email_link('summary_off', uid)}"]
    subject = f"{new} new application{'s' if new > 1 else ''} for your jobs" if new else \
        f"{reply(replies)} from applicants" if replies else f"{people(waiting)} waiting for your answer"
    send_email(user["email"], subject, "\n\n".join(parts))
    users_collection.update_one({"_id": user["_id"]}, {"$set": {"summary_sent_at": now}})
    return True


def interview_reminders(now: datetime) -> int:
    """Emails candidates about interviews in their tracker that are tomorrow (or today, when entered late)."""
    sent = 0
    # shortcut: reads every tracked job once a day; index interview_at past a few hundred thousand of them.
    for app in list(applications_collection.find({"interview_at": {"$gt": now, "$lte": now + REMIND_BEFORE}, "status": {"$ne": "rejected"}},
                                                 {"tailored": 0, "interview": 0})):
        # The recruiter's decision reaches the tracker only when it is opened, and nobody rejected should hear about an interview.
        sync_portal_stages({"id": app["user_id"]}, [app])
        if app["status"] == "rejected" or app.get("decision") == "withdrawn":
            continue
        # Claimed by the time itself, so two runs send one email and a moved interview gets a new one.
        if not applications_collection.update_one({"_id": app["_id"], "interview_reminded": {"$ne": app["interview_at"]}},
                                                  {"$set": {"interview_reminded": app["interview_at"]}}).modified_count:
            continue
        at, today = app["interview_at"] + INDIA, (now + INDIA).date()
        day = "today" if at.date() == today else "tomorrow" if at.date() == today + timedelta(days=1) else f"on {at:%A}"
        if notify(app["user_id"], f"Your interview is {day}: {app['title']} at {app['company']}",
                  f"Your interview is {day} at {at:%H:%M} (India time).\n\n{job_row(app, f'{at:%d %b}, {at:%H:%M}')}\n\n"
                  "The practice interview for this job is in your tracker, if you want a last run-through."):
            sent += 1
        else:  # not sent: the next run tries again
            applications_collection.update_one({"_id": app["_id"]}, {"$unset": {"interview_reminded": ""}})
    return sent


@router.post("/internal/daily")
def daily_emails(request: Request):
    """Run every morning: interview reminders, and the summary for the recruiters who chose this day."""
    if request.client is None or request.client.host not in LOCAL_HOSTS:
        raise HTTPException(status_code=404)
    if not email_configured():
        return {"sent": 0, "skipped": "email is not configured"}
    now, sent, failed = datetime.utcnow(), 0, 0
    reminders = interview_reminders(now)
    for user in list(users_collection.find({"role": "recruiter", "approved": True})):  # all at once: sending is slow, and a cursor left open expires
        if now.weekday() not in SUMMARY_DAYS[user.get("summary_email", DEFAULT_SUMMARY)]:
            continue
        try:
            sent += summary_for(user, now)
        except Exception as e:  # one bad address must not stop everyone else's email
            failed += 1
            print(f"Recruiter summary failed for {user['_id']}: {e}")
    return {"sent": sent, "failed": failed, "interview_reminders": reminders}


@router.post("/internal/weekly-digest")
async def weekly_digest(request: Request):
    if request.client is None or request.client.host not in LOCAL_HOSTS:
        raise HTTPException(status_code=404)
    if not email_configured():
        return {"sent": 0, "skipped": "email is not configured"}
    now, sent, failed = datetime.utcnow(), 0, 0
    wants = {"role": "candidate", "weekly_email": True}
    # shortcut: one user at a time in one request; move to a queue past a few hundred opted-in users.
    for u in list(users_collection.find(wants, {"_id": 1})):  # all ids at once: a cursor left open during a slow run expires
        # Read again, because they may have unsubscribed since, and claimed, so a second run cannot send it twice.
        user = users_collection.find_one_and_update(
            {**wants, "_id": u["_id"], "digest_run_at": {"$not": {"$gt": now - timedelta(days=6)}}}, {"$set": {"digest_run_at": now}})
        if not user:
            continue
        try:
            sent += await digest_for(user)
        except Exception as e:  # one bad address or feed must not stop everyone else's email
            failed += 1
            print(f"Weekly digest failed for {user['_id']}: {e}")
            users_collection.update_one({"_id": user["_id"]}, {"$unset": {"digest_run_at": ""}})  # so running it again reaches them
    failures = failures_this_week()
    owner = os.getenv("OWNER_EMAIL")
    if owner:
        try:
            await asyncio.to_thread(send_email, owner, "IntelliHire weekly health", owner_summary(sent, failed, failures))
        except Exception as e:
            print(f"Owner summary failed: {e}")
    return {"sent": sent, "failed": failed, "failures": failures}


def failures_this_week() -> dict:
    """Failed outside calls per source over the last 7 days, e.g. {"gemini": 3}."""
    # From midnight: each row counts one day and carries the time of that day's first failure.
    since = datetime.combine(datetime.utcnow().date() - timedelta(days=7), datetime.min.time())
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
