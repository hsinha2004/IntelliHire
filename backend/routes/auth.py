import hashlib
import os
import re
import secrets
import time
from datetime import datetime, timedelta
from typing import Literal, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Header, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from core import (APP_URL, ai_usage_collection, applications_collection, current_user, daily_caps, email_configured,
                  hash_password, jobs_collection, make_token, oid, parse_mongo_id, remove_resumes,
                  send_email, signups_collection, users_collection, verify_password)
from routes.jobs import remove_job

router = APIRouter()

def clean_email(email: str) -> str:
    return email.strip().lower()

EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"  # the shape of an address; owning it is checked by the emailed links and Google
MIN_PASSWORD = 8
FRESH_SIGN_IN_SECONDS = 600
SIGN_UP_TTL = timedelta(hours=24)
SIGN_UP_SENT = {"message": "Check your email to finish signing up. If it doesn't arrive in a few minutes, look in spam."}

class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=EMAIL)
    name: str = Field(min_length=1, max_length=100)
    role: Literal["candidate", "recruiter"]

class ConfirmSignUp(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=MIN_PASSWORD, max_length=128)

class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str

class AuthResponse(BaseModel):
    access_token: str
    user: UserResponse

MAIL_IP_DAILY_LIMIT = 50  # generous, because a whole campus can share one IP
MAIL_LIMIT_MESSAGE = "Too many emails requested from your network today. Please try again tomorrow."

def mail_cap(x_real_ip: Optional[str] = Header(None)):
    """Sign-up and reset emails go to any typed address: without a cap one script could use up the site's email quota.
    Every request counts, emailed or not, so a 429 never tells which addresses have an account."""
    with daily_caps([(f"mail:{x_real_ip}", MAIL_IP_DAILY_LIMIT, MAIL_LIMIT_MESSAGE)] if x_real_ip else []):
        yield

@router.post("/auth/register", dependencies=[Depends(mail_cap)])
def register_user(user: UserCreate):
    """Emails a link to finish sign-up. Answers the same whether or not the email has an account,
    so sign-up cannot tell anyone who is registered; the password is chosen on the link, so nobody
    can set one for an address they do not own."""
    email, now = clean_email(user.email), datetime.utcnow()
    if signups_collection.find_one({"email": email, "sent_at": {"$gt": now - RESET_RESEND}}):
        return SIGN_UP_SENT  # one email per address every 5 minutes, so nobody can flood an inbox
    if users_collection.find_one({"email": email}):
        pending = {}
        subject = "You already have an IntelliHire account"
        body = (f"Hi,\n\nSomeone, maybe you, tried to sign up with this email, but it already has an account.\n"
                f"\nSign in: {APP_URL}/login\nForgot your password? {APP_URL}/forgot-password\n\n"
                "If this wasn't you, ignore this email. Nothing has changed.")
    else:
        token = secrets.token_urlsafe(32)
        pending = {"token_hash": _token_hash(token), "name": user.name, "role": user.role}
        subject = "Finish creating your IntelliHire account"
        # Not the typed name: this goes to an address nobody has proved they own, so typed text would let anyone
        # send their own words and links in an IntelliHire email.
        body = ("Hi,\n\nChoose a password to finish creating your account. The link works for 24 hours.\n\n"
                f"Choose your password: {APP_URL}/confirm-sign-up?token={token}\n\nIf you did not sign up, ignore this email.")
    signups_collection.replace_one({"email": email}, {"email": email, "sent_at": now, "expires": now + SIGN_UP_TTL, **pending},
                                   upsert=True)
    if not email_configured():
        # shortcut: local servers have no email, so the link goes to the server log; production sets SMTP_HOST.
        print(f"Email is not set up. Sign-up email for {email}:\n{body}")
        return SIGN_UP_SENT
    try:
        send_email(email, subject, body)
    except Exception as e:
        print(f"Sign-up email failed: {e}")
        signups_collection.delete_one({"email": email})  # so "try again" really sends a new email
        raise HTTPException(status_code=502, detail="Could not send the email, please try again shortly")
    return SIGN_UP_SENT

@router.post("/auth/confirm-sign-up", response_model=AuthResponse)
def confirm_sign_up(body: ConfirmSignUp):
    pending = signups_collection.find_one_and_delete({"token_hash": _token_hash(body.token), "expires": {"$gt": datetime.utcnow()}})
    if not pending:
        raise HTTPException(status_code=400, detail="This sign-up link is invalid or has expired. Sign up again.")
    try:
        result = users_collection.insert_one({"email": pending["email"], "name": pending["name"], "role": pending["role"],
                                              "password_hash": hash_password(body.password), "email_verified": True,
                                              "created_at": datetime.utcnow()})
    except DuplicateKeyError:  # signed up with Google after the link was sent
        raise HTTPException(status_code=400, detail="This email already has an account. Sign in instead.")
    new_user = parse_mongo_id(users_collection.find_one({"_id": result.inserted_id}))
    return {"access_token": make_token(new_user["id"]), "user": new_user}


NO_ACCOUNT_HASH = hash_password(secrets.token_hex(16))  # checked when there is no account, so the answer takes as long either way

@router.post("/auth/login", response_model=AuthResponse)
def login_user(username: str = Form(...), password: str = Form(...)):
    """OAuth2-style form login: username=<email>&password=<password>"""
    user = users_collection.find_one({"email": clean_email(username)})
    # An account without a password (made before passwords existed) can only get one through "Forgot password".
    stored = (user or {}).get("password_hash")
    if not verify_password(password, stored or NO_ACCOUNT_HASH) or not stored:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    user = parse_mongo_id(user)
    return {"access_token": make_token(user["id"]), "user": user}


# ============== PASSWORD RESET ==============

RESET_TTL = timedelta(hours=1)
RESET_RESEND = timedelta(minutes=5)

class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)

class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=MIN_PASSWORD, max_length=128)

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

@router.post("/auth/forgot-password", dependencies=[Depends(mail_cap)])
def forgot_password(body: ForgotPasswordRequest, background: BackgroundTasks):
    """Emails a one-hour reset link. Answers the same, and as fast, whether or not the email is registered."""
    if not email_configured():
        raise HTTPException(status_code=503, detail="Password reset by email is not set up on this server yet")
    user = users_collection.find_one({"email": clean_email(body.email)})
    # At most one reset email per account every RESET_RESEND, so nobody can flood an inbox or burn the mail quota.
    if user and user.get("reset_expires", datetime.min) <= datetime.utcnow() + RESET_TTL - RESET_RESEND:
        token = secrets.token_urlsafe(32)
        users_collection.update_one({"_id": user["_id"]}, {"$set": {
            "reset_token_hash": _token_hash(token),  # only the hash is stored, so a DB leak cannot reset passwords
            "reset_expires": datetime.utcnow() + RESET_TTL,
        }})
        background.add_task(send_reset_email, user, token)
    return {"message": "If that email is registered, a reset link is on its way."}

def send_reset_email(user: dict, token: str):
    try:
        send_email(user["email"], "Reset your IntelliHire password",
                   f"Hi {user.get('name', '')},\n\nSomeone asked to reset your password. The link works for one hour.\n\n"
                   f"Reset password: {APP_URL}/reset-password?token={token}\n\nIf you did not ask for this, ignore this email.")
    except Exception as e:  # send_email counted the failure
        print(f"Reset email failed: {e}")
        # Clear the resend wait, so asking again really sends a new email.
        users_collection.update_one({"_id": user["_id"]}, {"$unset": {"reset_token_hash": "", "reset_expires": ""}})

@router.post("/auth/reset-password", response_model=AuthResponse)
def reset_password(body: ResetPasswordRequest):
    user = users_collection.find_one({"reset_token_hash": _token_hash(body.token), "reset_expires": {"$gt": datetime.utcnow()}})
    if not user:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired")
    users_collection.update_one({"_id": user["_id"]}, {
        "$set": {"password_hash": hash_password(body.password), "password_changed_at": int(time.time()), "email_verified": True},
        "$unset": {"reset_token_hash": "", "reset_expires": ""},
    })
    user = parse_mongo_id(user)
    return {"access_token": make_token(user["id"]), "user": user}


# ============== GOOGLE SIGN-IN ==============

class GoogleLogin(BaseModel):
    credential: str = Field(min_length=20, max_length=4096)
    role: Optional[Literal["candidate", "recruiter"]] = None  # only used when the email has no account yet; Login sends none

@router.get("/auth/config")
def auth_config():
    """The Google client ID is public; the sign-in button stays hidden until the server has one."""
    return {"google_client_id": os.getenv("GOOGLE_CLIENT_ID") or ""}

@router.post("/auth/google", response_model=AuthResponse)
def google_login(body: GoogleLogin):
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    if not client_id:
        raise HTTPException(status_code=503, detail="Google sign-in is not set up on this server")
    # shortcut: Google checks the signature and expiry for us, one call per sign-in; verify locally with its JWKS if sign-ins get heavy.
    try:
        r = httpx.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": body.credential}, timeout=10)
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Could not reach Google, please try again")
    if r.status_code >= 500:
        raise HTTPException(status_code=502, detail="Could not reach Google, please try again")
    info = r.json() if r.status_code == 200 else {}
    if (info.get("aud") != client_id or info.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
            or info.get("email_verified") != "true" or not info.get("email")):
        raise HTTPException(status_code=401, detail="Google sign-in failed")

    email = clean_email(info["email"])
    # Google has verified the address, so an existing account with it is theirs.
    user = users_collection.find_one({"email": email})
    if not user:
        if not body.role:  # a role cannot be changed later, so it is never guessed
            raise HTTPException(status_code=404, detail="There is no IntelliHire account for this Google email yet. "
                                                        "Choose \"Create one\" below, then continue with Google there.")
        try:
            users_collection.insert_one({"email": email, "name": (info.get("name") or email.split("@")[0])[:100],
                                         "role": body.role, "created_at": datetime.utcnow()})
        except DuplicateKeyError:  # signed up twice at the same moment
            pass
    update = {"$set": {"google_sub": info["sub"]}}
    if user and user.get("password_hash") and not user.get("google_sub") and not user.get("email_verified"):
        # Accounts made before sign-up emailed a link never proved they own the email, so someone else may know its
        # password: on first Google link the password and every session made with it stop working.
        update = {"$set": {"google_sub": info["sub"], "password_changed_at": int(time.time())}, "$unset": {"password_hash": ""}}
    user = users_collection.find_one_and_update({"email": email}, update, return_document=True)
    user = parse_mongo_id(user)
    return {"access_token": make_token(user["id"]), "user": user}


# ============== ACCOUNT ==============

class NameUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=100)

class PasswordChange(BaseModel):
    current_password: Optional[str] = Field(default=None, max_length=128)
    new_password: str = Field(min_length=MIN_PASSWORD, max_length=128)

class DeleteAccount(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: Optional[str] = Field(default=None, max_length=128)

@router.get("/users/me")
def get_me(user: dict = Depends(current_user)):
    return {"name": user.get("name", ""), "email": user["email"], "role": user["role"],
            "has_password": bool(user.get("password_hash")), "google_linked": bool(user.get("google_sub"))}

@router.patch("/users/me")
def update_me(body: NameUpdate, user: dict = Depends(current_user)):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name is empty")
    users_collection.update_one({"_id": oid(user["id"])}, {"$set": {"name": name}})
    return {"name": name}

@router.put("/users/me/password", response_model=AuthResponse)
def change_password(body: PasswordChange, user: dict = Depends(current_user)):
    """Signs out every other session; this one gets a fresh token. A Google-only account sets its first password."""
    if user.get("password_hash") and not verify_password(body.current_password or "", user["password_hash"]):
        raise HTTPException(status_code=400, detail="Current password is wrong")
    # A first password has no old one to ask for, so it needs a fresh Google sign-in: a stolen session must not be
    # able to add a password and keep the account after the session ends.
    if not user.get("password_hash") and time.time() - user["signed_in_at"] > FRESH_SIGN_IN_SECONDS:
        raise HTTPException(status_code=403, detail="For your safety, sign out, sign in with Google again, then set your password within 10 minutes.")
    users_collection.update_one({"_id": oid(user["id"])}, {"$set": {
        "password_hash": hash_password(body.new_password), "password_changed_at": int(time.time())}})
    return {"access_token": make_token(user["id"]), "user": user}

@router.post("/users/me/sign-out-everywhere")
def sign_out_everywhere(user: dict = Depends(current_user)):
    """Ends every session, this one too: tokens issued before now stop working, as after a password change."""
    users_collection.update_one({"_id": oid(user["id"])}, {"$set": {"password_changed_at": int(time.time()) + 1}})
    return {"message": "Signed out everywhere"}

@router.delete("/users/me")
def delete_me(body: DeleteAccount, user: dict = Depends(current_user)):
    """Deletes the account and everything it owns. Typing the email is the confirmation."""
    if clean_email(body.email) != user["email"]:
        raise HTTPException(status_code=400, detail="That is not your account's email")
    # a stolen session alone must not be enough to wipe an account that has a password
    if user.get("password_hash") and not verify_password(body.password or "", user["password_hash"]):
        raise HTTPException(status_code=400, detail="Password is wrong")
    for job in jobs_collection.find({"recruiter_id": user["id"]}, {"_id": 1}):
        remove_job(str(job["_id"]))
    remove_resumes({"user_id": user["id"]})
    applications_collection.delete_many({"user_id": user["id"]})
    ai_usage_collection.delete_many({"_id": {"$regex": f"^{re.escape(user['id'])}:"}})
    users_collection.delete_one({"_id": oid(user["id"])})
    return {"message": "Account deleted"}
