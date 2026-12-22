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

def create_indexes():
    """Run at start (and by the tests after they reset the database)."""
    # Emails are stored lower-case so "Harsh@Gmail.com" and "harsh@gmail.com" are one account.
    try:
        users_collection.create_index("email", unique=True)
    except Exception as e:  # duplicate emails already stored, or the DB is not reachable yet
        print(f"Warning: could not enforce unique emails: {e}")
    try:
        ai_usage_collection.create_index("created_at", expireAfterSeconds=2 * 86400)  # daily counters are useless after a day
    except Exception as e:
        print(f"Warning: could not set AI usage expiry: {e}")
    try:
        failures_collection.create_index("created_at", expireAfterSeconds=8 * 86400)  # a week for the weekly summary
    except Exception as e:
        print(f"Warning: could not set failure expiry: {e}")
    try:
        signups_collection.create_index("email", unique=True)
        signups_collection.create_index("expires", expireAfterSeconds=0)
    except Exception as e:
        print(f"Warning: could not set sign-up indexes: {e}")
    # One application per candidate and job, also when two resumes are sent at the same moment.
    try:
        resumes_collection.create_index([("user_id", 1), ("applied_jobs", 1)], unique=True,
                                        partialFilterExpression={"applied_jobs": {"$type": "string"}})
    except Exception as e:
        print(f"Warning: could not make applications unique: {e}")
    # One tracker entry per portal job and per job link, so a double-click on Apply cannot add two.
    for field in ("job_id", "url"):
        try:
            applications_collection.create_index([("user_id", 1), (field, 1)], unique=True,
                                                 partialFilterExpression={field: {"$type": "string"}})
        except Exception as e:
            print(f"Warning: could not make tracked {field}s unique: {e}")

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
    if not ObjectId.is_valid(id_str):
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

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return salt.hex() + "$" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()

def verify_password(password: str, stored: str) -> bool:
    salt_hex, _, digest = stored.partition("$")
    candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1).hex()
    return secrets.compare_digest(candidate, digest)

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
    """Posting jobs and uploading CVs fill the disk and run OCR, so a fresh sign-up cannot do either until approved."""
    if not user.get("approved"):
        raise HTTPException(status_code=403, detail="Your recruiter account is waiting for approval. You can post jobs and add CVs once it is approved.")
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

def remove_resumes(query: dict):
    """Delete resumes plus their PDF files and cached AI feedback."""
    for r in resumes_collection.find(query, {"file_path": 1}):
        if r.get("file_path") and os.path.exists(r["file_path"]):
            os.remove(r["file_path"])
        ai_feedback_cache.delete_many({"resume_id": str(r["_id"])})
    resumes_collection.delete_many(query)

def latest_resume(user_id: str) -> Optional[dict]:
    # without the saved live jobs (up to 50 full descriptions): no caller reads them, the weekly email only the location
    return resumes_collection.find_one({"user_id": user_id}, {"live_job_cache.jobs": 0}, sort=[("created_at", -1)])

def with_learned(resume: Optional[dict], user: dict) -> Optional[dict]:
    """The resume for match scores, with skills the user marked as learned counted as theirs."""
    if resume and user.get("learned_skills"):
        resume = {**resume, "skills": sorted(set(resume.get("skills", [])) | set(user["learned_skills"]))}
    return resume

def scoring_resume(user: dict) -> Optional[dict]:
    return with_learned(latest_resume(user["id"]), user)

def sign(purpose: str, value: str) -> str:
    """HMAC for links that act without a login, such as unsubscribe."""
    return hmac.new(SECRET_KEY, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()

def note_failure(source: str, error) -> None:
    """Logs a failed outside call and counts it for today, so outages show in the weekly summary after logs are gone."""
    print(f"{source} failed: {error}")
    try:
        failures_collection.update_one(
            {"_id": f"{source}:{datetime.utcnow():%Y-%m-%d}"},
            {"$inc": {"count": 1}, "$set": {"source": source, "last_error": str(error)[:300]},
             "$setOnInsert": {"created_at": datetime.utcnow()}}, upsert=True)
    except Exception as e:  # counting must never turn a handled failure into a crash
        print(f"Could not count the failure: {e}")

# ============== AI ==============

AI_DAILY_LIMIT = int(os.getenv("AI_DAILY_LIMIT") or 30)
# Accounts are free to make, so the per-account cap alone would let one person use the whole project's Gemini quota.
# Generous, because a whole campus can share one IP.
AI_IP_DAILY_LIMIT = int(os.getenv("AI_IP_DAILY_LIMIT") or 100)
ModelT = TypeVar("ModelT", bound=BaseModel)

@contextmanager
def daily_caps(caps: list):
    """Counts one use against each (key, limit, message) for today, 429 once one is used up; a failed use is not counted."""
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
    """Asks Gemini for a JSON object and validates it against `model`; 502 when the answer is unusable."""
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
        note_failure("gemini", f"malformed answer: {e}")
        raise HTTPException(status_code=502, detail="The AI returned an unusable answer, please try again")
    except Exception as e:
        note_failure("gemini", e)
        raise HTTPException(status_code=502, detail="The AI service is unavailable, please try again shortly")

# ============== EMAIL ==============

APP_URL = (os.getenv("APP_URL") or "http://localhost:5173").rstrip("/")

def email_configured() -> bool:
    return bool(os.getenv("SMTP_HOST") and os.getenv("MAIL_FROM"))

LINK_LINE = re.compile(r"^(?P<label>[^:]{1,60}?[:?])\s+(?P<url>https?://\S+)$")  # "Sign in: https://..."
INLINE_URL = re.compile(r"https?://[^\s<>\"]+[^\s<>\".,;:!?)]")
UNSUBSCRIBE_PATHS = ("/api/email/unsubscribe?", "/api/email/updates_off?")
BUTTON = ("display:inline-block;background:#F2A900;color:#121212;font-weight:700;font-size:15px;text-decoration:none;"
          "padding:12px 22px;border-radius:6px")


def is_unsubscribe(url: str) -> bool:
    return url.startswith(tuple(APP_URL + path for path in UNSUBSCRIBE_PATHS))


def email_html(subject: str, text: str) -> str:
    """The plain-text email as a branded page. A "Label: link" line to this site becomes a button and an unsubscribe
    link a footer button; other people's links (recruiters, job boards) stay plain links showing where they go."""
    esc = lambda s: html.escape(s, quote=True)
    linked = lambda s: INLINE_URL.sub(lambda m: f'<a href="{m[0]}" style="color:#8A5F00">{m[0]}</a>', esc(s))
    ours = lambda url: url == APP_URL or url.startswith(APP_URL + "/")  # not a look-alike such as APP_URL + ".evil.com"
    out, lines, unsubscribe = [], [], None

    def flush():
        if lines:
            out.append(f'<p style="margin:0 0 16px">{"<br>".join(lines)}</p>')
            lines.clear()

    for line in text.strip().split("\n"):
        line, m = line.strip(), LINK_LINE.match(line.strip())
        if not line:
            flush()
        elif m and is_unsubscribe(m["url"]):
            unsubscribe = m["url"]
        elif m and ours(m["url"]):
            flush()
            out.append(f'<p style="margin:4px 0 20px"><a href="{esc(m["url"])}" style="{BUTTON}">{esc(m["label"].rstrip(":"))}</a></p>')
        elif m:
            lines.append(f'{esc(m["label"])} <a href="{esc(m["url"])}" style="color:#8A5F00">{esc(urlparse(m["url"]).hostname or "link")}</a>')
        elif set(line) == {"-"}:
            flush()
            out.append('<hr style="border:none;border-top:1px solid #E4E4DF;margin:0 0 16px">')
        else:
            lines.append("&bull; " + linked(line[2:]) if line.startswith("- ") else linked(line))
    flush()
    footer = (f'<br><br><a href="{esc(unsubscribe)}" style="display:inline-block;padding:6px 14px;border:1px solid #C9C9C3;'
              f'border-radius:6px;color:#55554F;text-decoration:none">Unsubscribe</a>') if unsubscribe else ""
    return f"""<!doctype html><html><body style="margin:0;padding:0;background:#ECEDEA">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#ECEDEA"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#FFFFFF;border-radius:12px;border-top:4px solid #F2A900;font-family:Barlow,'Segoe UI',Helvetica,Arial,sans-serif;color:#121212">
<tr><td style="padding:20px 28px 0"><img src="{APP_URL}/logo.png" width="32" height="31" alt="" style="vertical-align:middle;border:0"><span style="font-size:18px;font-weight:700;vertical-align:middle;margin-left:10px">IntelliHire</span></td></tr>
<tr><td style="padding:20px 28px 4px;font-size:15px;line-height:1.6"><h1 style="font-size:21px;line-height:1.3;margin:0 0 20px">{esc(subject)}</h1>{"".join(out)}</td></tr>
<tr><td style="padding:16px 28px 24px;border-top:1px solid #E4E4DF;font-size:12px;line-height:1.5;color:#6B6B66">Sent by IntelliHire, <a href="{APP_URL}" style="color:#6B6B66">{esc(urlparse(APP_URL).hostname or "")}</a>{footer}</td></tr>
</table></td></tr></table></body></html>"""


def send_email(to: str, subject: str, body: str):
    """Mail over SMTP with STARTTLS (works with Brevo, Resend, Gmail app passwords...): plain text plus a branded HTML version."""
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.environ["MAIL_FROM"], to, subject
    msg["Date"], msg["Message-ID"] = formatdate(), make_msgid(domain=urlparse(APP_URL).hostname)
    msg.set_content(body)
    msg.add_alternative(email_html(subject, body), subtype="html")
    stop = next((m["url"] for m in map(LINK_LINE.match, reversed(body.split("\n"))) if m and is_unsubscribe(m["url"])), None)
    if stop:  # Gmail and others show their own Unsubscribe button for these, which sends a POST to the link
        msg["List-Unsubscribe"], msg["List-Unsubscribe-Post"] = f"<{stop}>", "List-Unsubscribe=One-Click"
        msg.policy = msg.policy.clone(max_line_length=998)  # the usual 78 would encode the long link and break it
    try:
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT") or 587), timeout=15) as smtp:
            smtp.starttls()
            if os.getenv("SMTP_USER"):
                smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(msg)
    except Exception as e:
        note_failure("email", e)
        raise
