"""Shared plumbing: database, auth, uploads, AI and email helpers."""
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import shutil
import smtplib
import ssl
import threading
import time
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from contextlib import contextmanager
from typing import Optional, Type, TypeVar
from urllib.parse import urlparse

from bson import ObjectId
from dotenv import load_dotenv
from fastapi import Depends, Header, HTTPException, UploadFile
import httpx
from pydantic import BaseModel, ValidationError
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure

load_dotenv()

# Database setup
client = MongoClient(os.getenv("MONGO_URI") or "mongodb://localhost:27017")
db = client.get_database(os.getenv("MONGO_DB", "intellihire"))

users_collection = db["users"]
resumes_collection = db["resumes"]
jobs_collection = db["jobs"]
ai_feedback_cache = db["ai_feedback_cache"]
applications_collection = db["applications"]
ai_usage_collection = db["ai_usage"]
signups_collection = db["signups"]  # sign-up links not yet used; gone after a day
failures_collection = db["failures"]  # failed calls to Gemini, job boards, GitHub and email, counted per day
messages_collection = db["messages"]  # what recruiters and applicants write to each other, per job and candidate

def create_indexes():
    """Run at start (and by the tests after they reset the database). Each on its own: one that fails, because old data
    breaks its rule or the database is not reachable yet, must not stop the others."""
    once = lambda field: {"unique": True, "partialFilterExpression": {field: {"$type": "string"}}}
    for collection, keys, options in (
        # Emails are stored lower-case so "Harsh@Gmail.com" and "harsh@gmail.com" are one account.
        (users_collection, "email", {"unique": True}),
        (signups_collection, "email", {"unique": True}),
        (signups_collection, "expires", {"expireAfterSeconds": 0}),
        (ai_usage_collection, "created_at", {"expireAfterSeconds": 2 * 86400}),  # daily counters are useless after a day
        (failures_collection, "created_at", {"expireAfterSeconds": 8 * 86400}),  # a week for the weekly summary
        # One application per candidate and job, also when two resumes are sent at the same moment.
        (resumes_collection, [("user_id", 1), ("applied_jobs", 1)], once("applied_jobs")),
        # One tracker entry per portal job and per job link, so a double-click on Apply cannot add two.
        (applications_collection, [("user_id", 1), ("job_id", 1)], once("job_id")),
        (applications_collection, [("user_id", 1), ("url", 1)], once("url")),
        # The lookups behind every page, so they stay fast with thousands of people.
        (resumes_collection, [("user_id", 1), ("created_at", -1)], {}),
        (resumes_collection, "applied_jobs", {}),
        (resumes_collection, "job_id", {}),
        (applications_collection, "user_id", {}),
        (jobs_collection, "recruiter_id", {}),
        (ai_feedback_cache, "resume_id", {}),
        (messages_collection, [("job_id", 1), ("candidate_id", 1), ("at", 1)], {}),
        (messages_collection, "candidate_id", {}),
    ):
        try:
            collection.create_index(keys, **options)
        except Exception as e:
            print(f"Warning: could not create the index {keys} on {collection.name}: {e}")
            if isinstance(e, ConnectionFailure):  # every other one would wait 30 seconds for the same answer
                return

create_indexes()

# Ensure upload directory exists
UPLOAD_DIR = "./uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

# Helper function to parse MongoDB ObjectId
def parse_mongo_id(doc):
    if not doc: return doc
    if "_id" in doc:
        doc["id"] = str(doc.pop("_id"))
    for key, value in doc.items():
        if isinstance(value, ObjectId):
            doc[key] = str(value)
    return doc

def oid(id_str: str) -> ObjectId:
    # Only as we write them: "ABC..." finds the same job as "abc...", but would count as another one in lists of applied jobs.
    if not ObjectId.is_valid(id_str) or str(ObjectId(id_str)) != id_str:
        raise HTTPException(status_code=400, detail="Invalid ID format")
    return ObjectId(id_str)

MIN_FREE_DISK_BYTES = 2 * 1024**3  # keep room for backups, Docker and deploys

def read_pdf_upload(file: UploadFile) -> bytes:
    """Returns the upload's bytes, or None if it is not a PDF. Raises 413 past the size limit, 507 when the disk is nearly full."""
    if not (file.filename or "").lower().endswith(".pdf"):
        return None
    if shutil.disk_usage(UPLOAD_DIR).free < MIN_FREE_DISK_BYTES:
        raise HTTPException(status_code=507, detail="The server is out of storage space, please try again later")
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"{file.filename} is larger than 10 MB")
    return content

# ============== AUTH ==============

# shortcut: a random per-process key logs everyone out on restart and breaks multiple workers; set SECRET_KEY in production.
SECRET_KEY = (os.getenv("SECRET_KEY") or secrets.token_hex(32)).encode()
TOKEN_TTL_SECONDS = 7 * 24 * 3600

_scrypt_slots = threading.BoundedSemaphore(2)  # each check needs 16 MB, so 31 sign-ins at once would need half the server
SCRYPT_P = 5  # OWASP's minimum with 16 MB. Can be raised: every hash ends with the value it was made with

def _scrypt(password: str, salt: bytes, p: int) -> str:
    with _scrypt_slots:
        return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=p).hex()

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"{salt.hex()}${_scrypt(password, salt, SCRYPT_P)}${SCRYPT_P}"

def _hash_parts(stored: str) -> tuple:
    salt, digest, p = (stored + "$1").split("$")[:3]  # hashes from before 2026-12-25 do not name their value, which was 1
    return bytes.fromhex(salt), digest, int(p)

def verify_password(password: str, stored: str) -> bool:
    salt, digest, p = _hash_parts(stored)
    right = secrets.compare_digest(_scrypt(password, salt, p), digest)
    if p < SCRYPT_P:
        _scrypt(password, salt, SCRYPT_P - p)  # as slow as a new hash, or a quick answer would show that the account exists
    return right

def weak_hash(stored: str) -> bool:
    return _hash_parts(stored)[2] < SCRYPT_P

def make_token(user_id: str) -> str:
    payload = f"{user_id}.{int(time.time()) + TOKEN_TTL_SECONDS}"
    return payload + "." + hmac.new(SECRET_KEY, payload.encode(), hashlib.sha256).hexdigest()

def read_token(token: str) -> Optional[str]:
    """Returns the user id of a valid, unexpired token, else None."""
    payload, _, sig = token.rpartition(".")
    user_id, _, expires = payload.partition(".")
    expected = hmac.new(SECRET_KEY, payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig.encode(), expected.encode()) or not expires.isdigit() or int(expires) < time.time():
        return None
    return user_id

def current_user(authorization: Optional[str] = Header(None), x_real_ip: Optional[str] = Header(None)) -> dict:
    user_id = read_token((authorization or "").removeprefix("Bearer "))
    user = users_collection.find_one({"_id": ObjectId(user_id)}) if user_id and ObjectId.is_valid(user_id) else None
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    # A password reset signs out every session issued before it.
    issued_at = int(authorization.rsplit(".", 2)[-2]) - TOKEN_TTL_SECONDS
    if issued_at < user.get("password_changed_at", 0):
        raise HTTPException(status_code=401, detail="Session expired, please sign in again")
    # nginx sets X-Real-IP itself, so a client cannot fake it; absent when the API is called directly (local runs, tests)
    return {**parse_mongo_id(user), "signed_in_at": issued_at, "ip": x_real_ip}

def approved_recruiter_ids() -> list:
    """Recruiters checked by the site owner (ops/approve-recruiter.sh). Only their jobs reach candidates,
    so signing up as a recruiter cannot be used to collect applicants' CVs."""
    return [str(u["_id"]) for u in users_collection.find({"role": "recruiter", "approved": True}, {"_id": 1})]

def current_recruiter(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "recruiter":
        raise HTTPException(status_code=403, detail="Recruiters only")
    return user

def approved_recruiter(user: dict = Depends(current_recruiter)) -> dict:
    """Everything that reaches candidates or their CVs. A fresh sign-up can do none of it until approved, nor a recruiter
    whose approval was taken back."""
    if not user.get("approved"):
        raise HTTPException(status_code=403, detail="Your recruiter account is waiting for approval. You can post jobs and see applicants once it is approved.")
    return user

def own_resume(resume_id: str, user: dict) -> dict:
    resume = resumes_collection.find_one({"_id": oid(resume_id), "user_id": user["id"]})
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return resume

def own_job(job_id: str, user: dict) -> dict:
    job = jobs_collection.find_one({"_id": oid(job_id), "recruiter_id": user["id"]})
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job

def add_resume(doc: dict) -> ObjectId:
    """Saves a resume whose PDF is on the disk already. If that fails the PDF goes too: without a row nothing would ever delete it."""
    try:
        return resumes_collection.insert_one(doc).inserted_id
    except Exception:
        os.remove(doc["file_path"])
        raise

def remove_resumes(query: dict):
    """Delete resumes plus their PDF files and cached AI feedback."""
    for r in resumes_collection.find(query, {"file_path": 1}):
        if r.get("file_path") and os.path.exists(r["file_path"]):
            os.remove(r["file_path"])
        ai_feedback_cache.delete_many({"resume_id": str(r["_id"])})
    resumes_collection.delete_many(query)

def active_resume(user_id: str) -> Optional[dict]:
    """The resume that match scores use: the one the candidate chose, or else the newest."""
    light = {"live_job_cache.jobs": 0}  # not the saved live jobs, up to 50 full descriptions
    chosen = (users_collection.find_one({"_id": ObjectId(user_id)}, {"active_resume_id": 1}) or {}).get("active_resume_id")
    return (chosen and resumes_collection.find_one({"_id": ObjectId(chosen), "user_id": user_id}, light)) \
        or resumes_collection.find_one({"user_id": user_id}, light, sort=[("created_at", -1)])

def with_learned(resume: Optional[dict], user: dict) -> Optional[dict]:
    """The resume for match scores, with skills the user marked as learned counted as theirs."""
    if resume and user.get("learned_skills"):
        resume = {**resume, "skills": sorted(set(resume.get("skills", [])) | set(user["learned_skills"]))}
    return resume

def scoring_resume(user: dict) -> Optional[dict]:
    return with_learned(active_resume(user["id"]), user)

def sign(purpose: str, value: str) -> str:
    """HMAC for links that act without a login, such as unsubscribe."""
    return hmac.new(SECRET_KEY, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()

def note_failure(source: str, error) -> None:
    """Logs a failed outside call and counts it for today, so outages show in the weekly summary after logs are gone."""
    error = re.sub(r"[^\s<>]+@[^\s<>]+", "(address)", str(error))  # a refused email names the person it was for
    print(f"{source} failed: {error}")
    try:
        failures_collection.update_one(
            {"_id": f"{source}:{datetime.utcnow():%Y-%m-%d}"},
            {"$inc": {"count": 1}, "$set": {"source": source, "last_error": error[:300]},
             "$setOnInsert": {"created_at": datetime.utcnow()}}, upsert=True)
    except Exception as e:  # counting must never turn a handled failure into a crash
        print(f"Could not count the failure: {e}")

# ============== AI ==============

AI_DAILY_LIMIT = int(os.getenv("AI_DAILY_LIMIT") or 30)
# Accounts are free to make, so the per-account cap alone would let one person use the whole project's Gemini quota.
# Generous, because a whole campus can share one IP.
AI_IP_DAILY_LIMIT = int(os.getenv("AI_IP_DAILY_LIMIT") or 100)
ModelT = TypeVar("ModelT", bound=BaseModel)

class Counted(HTTPException):
    """A failure that still used up what a daily cap protects, such as an AI answer nobody could use."""

@contextmanager
def daily_caps(caps: list):
    """Counts one use against each (key, limit, message) for today, 429 once one is used up. A failed use is not counted,
    unless it is a Counted one."""
    day = f"{datetime.utcnow():%Y-%m-%d}"
    counted = []
    def undo():
        for k in counted:
            ai_usage_collection.update_one({"_id": k}, {"$inc": {"count": -1}})
    for key, limit, message in caps:
        key = f"{key}:{day}"
        doc = ai_usage_collection.find_one_and_update(
            {"_id": key}, {"$inc": {"count": 1}, "$setOnInsert": {"created_at": datetime.utcnow()}},
            upsert=True, return_document=True,
        )
        counted.append(key)
        if doc["count"] > limit:
            undo()
            raise HTTPException(status_code=429, detail=message)
    try:
        yield
    except Counted:
        raise
    except Exception:
        undo()
        raise

def ai_quota(user: dict):
    """Counts one AI generation against the user's and their network's daily caps."""
    caps = [(user["id"], AI_DAILY_LIMIT, f"Daily AI limit reached ({AI_DAILY_LIMIT}). It resets at midnight UTC.")]
    if user.get("ip"):
        caps.append((f"ip:{user['ip']}", AI_IP_DAILY_LIMIT, "Too many AI requests from your network today. It resets at midnight UTC."))
    return daily_caps(caps)

# Flash-Lite: ~4 s per resume review vs ~30 s on Flash, and the free tier allows 500 requests/day vs 20.
# shortcut: free-tier limits are per Google project, shared by all users; set up billing past ~500 AI calls a day.
AI_MODEL = "gemini-3.5-flash-lite"
AI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{AI_MODEL}:generateContent"

def ai_json(prompt: str, model: Type[ModelT], temperature: float = 0.2) -> ModelT:
    """Asks Gemini for a JSON object and validates it against `model`; 502 when the answer is unusable. An answer that came
    too late or broken was still made, so it counts against the daily limits."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY is not set")
    try:
        for attempt in range(4):
            r = httpx.post(AI_URL, headers={"x-goog-api-key": api_key}, timeout=60, json={  # header, so the key never lands in URL logs
                "contents": [{"parts": [{"text": prompt}]}],
                # the schema makes Gemini return every field; asked only in the prompt it sometimes skipped some
                "generationConfig": {"temperature": temperature, "responseMimeType": "application/json",
                                     "responseJsonSchema": model.model_json_schema()},
            })
            if r.status_code != 503 or attempt == 3:
                break
            time.sleep(2 * 2 ** attempt)  # the free tier answers 503 "overloaded" for seconds at a time: wait 2, 4, 8 s
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return model.model_validate_json(text.strip())  # also refuses half an emoji, which could not be saved
    except (json.JSONDecodeError, ValidationError, TypeError, KeyError, IndexError) as e:  # KeyError: answer blocked or empty
        # a ValidationError quotes the answer, which can hold parts of a resume
        note_failure("gemini", f"malformed answer: {[(x['type'], x['loc']) for x in e.errors()] if isinstance(e, ValidationError) else repr(e)}")
        raise Counted(status_code=502, detail="The AI returned an unusable answer, please try again")
    except httpx.ReadTimeout as e:
        note_failure("gemini", f"no answer in time: {e}")
        raise Counted(status_code=502, detail="The AI took too long to answer, please try again shortly")
    except Exception as e:
        note_failure("gemini", e)
        raise HTTPException(status_code=502, detail="The AI service is unavailable, please try again shortly")

# ============== EMAIL ==============

APP_URL = (os.getenv("APP_URL") or "http://localhost:5173").rstrip("/")

def email_configured() -> bool:
    return bool(os.getenv("SMTP_HOST") and os.getenv("MAIL_FROM"))

LINK_LINE = re.compile(r"^(?P<label>[^:]{1,60}?[:?])\s+(?P<url>https?://\S+)$")  # "Sign in: https://..."
INLINE_URL = re.compile(r"https?://[^\s<>\"]+[^\s<>\".,;:!?)]")
OFF_LINKS = ("unsubscribe", "updates_off", "summary_off")  # the /api/email/ links that stop an email
SANS = "font-family:Barlow,'Segoe UI',Helvetica,Arial,sans-serif"
BOARD = "font-family:'Barlow Condensed','Arial Narrow',Arial,sans-serif;text-transform:uppercase;letter-spacing:.03em"
BUTTON = "display:inline-block;padding:11px 20px;font-size:15px;font-weight:600;text-decoration:none"
COUNTS = re.compile(r"\d+ [a-z]+(, \d+ [a-z]+)+")  # "5 applied, 1 waiting": columns on the board
STATUS_COLORS = {"shortlisted": "#F2A900", "accepted": "#8FDA99", "not selected": "#A9ABA6"}  # as on the site's boards


def is_unsubscribe(url: str) -> bool:
    return url.startswith(tuple(f"{APP_URL}/api/email/{purpose}?" for purpose in OFF_LINKS))


def board_row(title: str, place: str, status: str, *details: str) -> str:
    """One job in an email's text. Other people's words lose their tabs and line breaks here, so they cannot add rows."""
    clean = lambda s: " ".join((s or "").split())
    return "\n".join(["\t".join(map(clean, (title, place, status))), *filter(None, map(clean, details))])


def status_color(status: str) -> str:
    score = re.match(r"(\d+)% match$", status)
    if score:
        return "#8FDA99" if int(score[1]) >= 75 else "#F4F4F0" if int(score[1]) >= 50 else "#FF7A6E"
    return "#F2A900" if status.endswith(" new") and status != "0 new" else STATUS_COLORS.get(status.lower(), "#F4F4F0")


def email_html(text: str) -> str:
    """The plain-text email as a page: a letter, plus the site's departure board for jobs. Blank lines separate parts:
    a line with tabs (board_row) is a job on the board, "> " lines are somebody else's words, a "Label: link" line to
    this site is a button and an unsubscribe link goes to the footer. Other people's links show where they go."""
    esc = lambda s: html.escape(s, quote=True)
    linked = lambda s: INLINE_URL.sub(lambda m: f'<a href="{m[0]}" style="color:#121212">{m[0]}</a>', esc(s))
    ours = lambda url: url == APP_URL or url.startswith(APP_URL + "/")  # not a look-alike such as APP_URL + ".evil.com"
    host = lambda url: esc(urlparse(url).hostname or "link")
    out, board, unsubscribe = [], [], None
    # The board is the dark thing in an email, so a button next to one is only outlined.
    fill, ink = ("#FFFFFF", "#121212") if "\t" in text else ("#121212", "#FFFFFF")

    def flush_board():
        if board:
            out.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#121212" style="background:#121212;border-radius:6px;margin:4px 0 24px">{"".join(board)}</table>')
            board.clear()

    for part in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in part.split("\n")]
        quoted = lines[0].startswith(">")
        if lines[0].count("\t") == 2 and not quoted:
            title, place, status = lines[0].split("\t")
            details, counts = [], ""
            for line in lines[1:]:
                m = LINK_LINE.match(line)
                if COUNTS.fullmatch(line):
                    cells = "".join(f'<td width="20%" style="{BOARD};letter-spacing:0;text-transform:none;color:#A9ABA6;font-size:12px;line-height:1.4">'
                                    f'<span style="font-size:18px;color:{"#A9ABA6" if n == "0" else "#F4F4F0"}">{n}</span><br>{word.capitalize()}</td>'
                                    for n, word in (count.split(" ") for count in line.split(", ")))
                    counts = f'<tr><td colspan="2" style="padding:0 18px 15px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>{cells}</tr></table></td></tr>'
                    continue
                details.append(f'<a href="{esc(m["url"])}" style="color:#F4F4F0">{esc(m["label"].rstrip(":"))} {host(m["url"])}</a>' if m else esc(line))
            edge = "border-top:1px solid #333538;" if board else ""
            board.append(
                f'<tr><td valign="top" style="{edge}padding:15px 12px 15px 18px;{BOARD};color:#F4F4F0;font-size:18px;line-height:1.3;font-weight:600">{esc(title)}'
                f'<div style="color:#A9ABA6;font-size:14px;line-height:1.5;font-weight:400">{"<br>".join(filter(None, [esc(place), *details]))}</div></td>'
                f'<td valign="top" align="right" style="{edge}padding:15px 18px 15px 0;{BOARD};color:{status_color(status)};font-size:18px;line-height:1.3;font-weight:600;white-space:nowrap">{esc(status)}</td></tr>{counts}')
            continue
        flush_board()
        if quoted:
            words = "<br>".join(linked(line.lstrip("> ") if line.startswith(">") else line) for line in lines)
            out.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 20px"><tr><td bgcolor="#F1F2EF" style="background:#F1F2EF;border-radius:6px;padding:16px 18px">{words}</td></tr></table>')
            continue
        kept = []
        for line in lines:
            m = LINK_LINE.match(line)
            if m and is_unsubscribe(m["url"]):
                unsubscribe = m["url"]
            elif m and ours(m["url"]):
                kept.append(f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:4px 0 8px"><tr><td bgcolor="{fill}" style="background:{fill};border:1px solid #121212;border-radius:6px"><a href="{esc(m["url"])}" style="{BUTTON};color:{ink}">{esc(m["label"].rstrip(":"))}</a></td></tr></table>')
            elif m:
                kept.append(f'{esc(m["label"])} <a href="{esc(m["url"])}" style="color:#121212">{host(m["url"])}</a><br>')
            else:
                kept.append(linked(line) + "<br>")
        if kept:
            out.append(f'<div style="margin:0 0 18px">{"".join(kept).removesuffix("<br>")}</div>')
    flush_board()
    footer = (f' &nbsp; <a href="{esc(unsubscribe)}" style="color:#5F6368;border:1px solid #D4D6D2;border-radius:5px;padding:4px 10px;text-decoration:none;white-space:nowrap">Unsubscribe</a>') if unsubscribe else ""
    # Left-aligned on plain white, so it reads as a letter; "light only" stops mail apps recolouring half of it.
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="color-scheme" content="light only"></head>
<body style="margin:0;padding:0;background:#FFFFFF"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#FFFFFF">
<tr><td style="padding:24px 20px 0;{SANS};color:#121212;font-size:17px;font-weight:700"><img src="{APP_URL}/logo.png" width="30" height="29" alt="" style="vertical-align:middle;border:0;background:#FFFFFF;border-radius:15px"><span style="vertical-align:middle;margin-left:9px">IntelliHire</span></td></tr>
<tr><td style="padding:24px 20px 8px;{SANS};color:#121212;font-size:16px;line-height:1.55;overflow-wrap:anywhere;word-break:break-word">{"".join(out)}</td></tr>
<tr><td style="padding:0 20px 28px"><div style="border-top:1px solid #D4D6D2;padding-top:16px;{SANS};font-size:13px;line-height:2;color:#5F6368">Sent by IntelliHire, <a href="{APP_URL}" style="color:#5F6368">{host(APP_URL)}</a>{footer}</div></td></tr>
</table></body></html>"""


def send_email(to: str, subject: str, body: str):
    """Mail over SMTP with STARTTLS (works with Brevo, Resend, Gmail app passwords...): plain text plus an HTML version."""
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.environ["MAIL_FROM"], to, subject
    msg["Date"], msg["Message-ID"] = formatdate(), make_msgid(domain=urlparse(APP_URL).hostname)
    msg.set_content(body)
    msg.add_alternative(email_html(body), subtype="html")
    stop = next((m["url"] for m in map(LINK_LINE.match, reversed(body.split("\n"))) if m and is_unsubscribe(m["url"])), None)
    if stop:  # Gmail and others show their own Unsubscribe button for these, which sends a POST to the link
        msg["List-Unsubscribe"], msg["List-Unsubscribe-Post"] = f"<{stop}>", "List-Unsubscribe=One-Click"
        msg.policy = msg.policy.clone(max_line_length=998)  # the usual 78 would encode the long link and break it
    try:
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT") or 587), timeout=15) as smtp:
            smtp.starttls(context=ssl.create_default_context())  # without it any certificate is accepted
            if os.getenv("SMTP_USER"):
                smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(msg)
    except Exception as e:
        note_failure("email", e)
        raise
