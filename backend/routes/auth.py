import hashlib
import secrets
import time
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from core import (APP_URL, current_user, email_configured, hash_password, make_token, parse_mongo_id,
                  send_email, users_collection, verify_password)

router = APIRouter()

def clean_email(email: str) -> str:
    return email.strip().lower()

class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=6, max_length=128)
    role: Literal["candidate", "recruiter"]

class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str

class AuthResponse(BaseModel):
    access_token: str
    user: UserResponse

@router.post("/auth/register", response_model=AuthResponse)
def register_user(user: UserCreate):
    """Register a new user"""
    if users_collection.find_one({"email": clean_email(user.email)}):
        raise HTTPException(status_code=400, detail="Email already registered")

    user_dict = user.model_dump(exclude={"password"})
    user_dict["email"] = clean_email(user.email)
    user_dict["password_hash"] = hash_password(user.password)
    user_dict["created_at"] = datetime.utcnow()
    try:
        result = users_collection.insert_one(user_dict)
    except DuplicateKeyError:  # the same email registered at the same moment
        raise HTTPException(status_code=400, detail="Email already registered")

    new_user = parse_mongo_id(users_collection.find_one({"_id": result.inserted_id}))
    return {"access_token": make_token(new_user["id"]), "user": new_user}


@router.post("/auth/login", response_model=AuthResponse)
def login_user(username: str = Form(...), password: str = Form(...)):
    """OAuth2-style form login: username=<email>&password=<password>"""
    user = users_collection.find_one({"email": clean_email(username)})
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.get("password_hash"):
        # shortcut: accounts made before passwords existed claim theirs on first login; drop this once every old account has logged in.
        if len(password) < 6:
            raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
        users_collection.update_one({"_id": user["_id"]}, {"$set": {"password_hash": hash_password(password)}})
    elif not verify_password(password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    user = parse_mongo_id(user)
    return {"access_token": make_token(user["id"]), "user": user}


# ============== USER ENDPOINTS ==============

@router.get("/users/{user_id}", response_model=UserResponse)
def get_user(user_id: str, user: dict = Depends(current_user)):
    if user_id != user["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    return user


# ============== PASSWORD RESET ==============

RESET_TTL = timedelta(hours=1)

class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)

class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=6, max_length=128)

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

@router.post("/auth/forgot-password")
def forgot_password(body: ForgotPasswordRequest):
    """Emails a one-hour reset link. Answers the same whether or not the email is registered."""
    if not email_configured():
        raise HTTPException(status_code=503, detail="Password reset by email is not set up on this server yet")
    user = users_collection.find_one({"email": clean_email(body.email)})
    if user:
        token = secrets.token_urlsafe(32)
        users_collection.update_one({"_id": user["_id"]}, {"$set": {
            "reset_token_hash": _token_hash(token),  # only the hash is stored, so a DB leak cannot reset passwords
            "reset_expires": datetime.utcnow() + RESET_TTL,
        }})
        try:
            send_email(user["email"], "Reset your IntelliHire password",
                       f"Hi {user.get('name', '')},\n\nReset your password here (the link works for one hour):\n"
                       f"{APP_URL}/reset-password?token={token}\n\nIf you did not ask for this, ignore this email.")
        except Exception as e:
            print(f"Reset email failed: {e}")
            raise HTTPException(status_code=502, detail="Could not send the email, please try again shortly")
    return {"message": "If that email is registered, a reset link is on its way."}

@router.post("/auth/reset-password", response_model=AuthResponse)
def reset_password(body: ResetPasswordRequest):
    user = users_collection.find_one({"reset_token_hash": _token_hash(body.token), "reset_expires": {"$gt": datetime.utcnow()}})
    if not user:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired")
    users_collection.update_one({"_id": user["_id"]}, {
        "$set": {"password_hash": hash_password(body.password), "password_changed_at": int(time.time())},
        "$unset": {"reset_token_hash": "", "reset_expires": ""},
    })
    user = parse_mongo_id(user)
    return {"access_token": make_token(user["id"]), "user": user}
