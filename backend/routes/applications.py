"""Candidate job-search tracker: saved jobs move through a pipeline, get match scores against the
active resume (kept as a history), and can be tailored with AI. A job applied to on IntelliHire shows the score its
recruiter sees: the resume that was sent, on the job as it reads now."""
import hashlib
from datetime import datetime
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from core import (active_resume, ai_quota, applications_collection, current_user, ai_json, daily_caps, jobs_collection,
                  messages_collection, oid, parse_mongo_id, resumes_collection, scoring_resume, users_collection)
from nlp import nlp_pipeline

router = APIRouter()

Status = Literal["saved", "applied", "interview", "offer", "rejected"]
# A portal job's stage follows the recruiter's decision; "withdrawn" means the candidate pulled the application.
STAGE_FOR_DECISION = {"pending": "applied", "shortlisted": "interview", "accepted": "offer", "rejected": "rejected",
                      "withdrawn": "saved"}
MAX_TAILORED_VERSIONS = 5
MAX_SCORE_HISTORY = 50
MAX_APPLICATIONS = 200  # keeps each full re-score (rescore, "mark as learned") small
HTTP_URL = r"(?i)^https?://"  # rejects javascript: and data: links, which would run code when clicked


class ApplicationCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    company: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=20000)
    url: Optional[str] = Field(None, max_length=2000, pattern=HTTP_URL)
    location: Optional[str] = Field(None, max_length=200)
    source: Optional[str] = Field(None, max_length=50)
    status: Status = "saved"
    notes: str = Field("", max_length=5000)


class ApplicationUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    company: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=20000)
    url: Optional[str] = Field(None, max_length=2000, pattern=HTTP_URL)
    location: Optional[str] = Field(None, max_length=200)
    status: Optional[Status] = None
    notes: Optional[str] = Field(None, max_length=5000)
    interview_at: Optional[datetime] = None  # null clears it


class BulletRewrite(BaseModel):
    original: str
    rewritten: str
    reason: str


class TailoredResume(BaseModel):
    summary: str
    bullets: List[BulletRewrite]
    keywords_to_add: List[str]
    cover_letter: str


def own_application(app_id: str, user: dict) -> dict:
    app = applications_collection.find_one({"_id": oid(app_id), "user_id": user["id"]})
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


def score_against(resume: Optional[dict], title: str, description: str, must_have: tuple = (), experience: str = "") -> Optional[dict]:
    """Match score of a resume for this job, or None when there is nothing to compare. A job posted here can also name
    the skills it must have and the experience it asks for."""
    if not resume or not description.strip():
        return None
    job_skills = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(f"{title} {description}"))
    m = nlp_pipeline.match_resume_to_job(resume.get("extracted_text", ""), description,
                                         resume.get("skills", []), job_skills, title, must_have, experience)
    return {"score": m["similarity_score"], "matched_skills": m["matched_skills"], "missing_skills": m["missing_skills"],
            "must_have": sorted(must_have), "years": m["years"], "parts": m["parts"], "resume_id": str(resume["_id"]), "at": datetime.utcnow()}


def apply_score(app: dict, resume: Optional[dict]) -> dict:
    """$set/$push update that records a new score, or {} when it cannot be scored."""
    # a job applied to here and withdrawn from keeps its must-haves and years
    job = (jobs_collection.find_one({"_id": ObjectId(app["job_id"])}, JOB_FIELDS) if app.get("job_id") else None) or {}
    s = score_job(resume, {**job, "title": app["title"], "description": app.get("description", "")})
    if "resume_id" not in s:
        return {}
    point = {"score": s["score"], "resume_id": s["resume_id"], "at": s["at"]}
    return {"$set": {"match": s}, "$push": {"score_history": {"$each": [point], "$slice": -MAX_SCORE_HISTORY}}}


SCORE_VERSION = 8  # bump when scoring or skill rules change, so stored scores of sent applications are made again
# What portal_fields and score_job read from a job
JOB_FIELDS = {"title": 1, "company": 1, "description": 1, "location": 1, "experience_required": 1, "must_have_skills": 1, "closed_at": 1}


def job_fingerprint(job: dict) -> str:
    """Changes whenever something the score depends on does, so an edited job is scored afresh."""
    text = "|".join([str(SCORE_VERSION), job.get("title", ""), job.get("description", ""), job.get("experience_required") or "",
                     *sorted(job.get("must_have_skills") or [])])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def score_job(resume: Optional[dict], job: dict) -> dict:
    """Score for a job posted here; 0 when there is nothing to compare."""
    return score_against(resume, job.get("title", ""), job.get("description", ""), tuple(job.get("must_have_skills") or ()),
                         job.get("experience_required") or "") or {"score": 0.0, "matched_skills": [], "missing_skills": []}


def stored_score(resume: dict, job: dict) -> dict:
    """The resume's score for this job, made once and kept: a resume never changes, and a new upload is a new resume."""
    job_id, key = str(job["_id"]), job_fingerprint(job)
    kept = (resume.get("job_scores") or {}).get(job_id)
    if kept and kept.get("key") == key:
        return kept
    m = score_job(resume, job)
    kept = {"key": key, **{k: m.get(k) for k in ("score", "matched_skills", "missing_skills", "must_have", "years", "parts")}}
    resumes_collection.update_one({"_id": resume["_id"]}, {"$set": {f"job_scores.{job_id}": kept}})
    return kept


def sent_here(app: dict) -> bool:
    """A live application on IntelliHire: its score and text follow the job and the resume that was sent."""
    return bool(app.get("job_id")) and app.get("decision") not in ("withdrawn", "closed")


def follow_sent(app: dict, resume: dict, job: dict) -> None:
    """Gives a tracked application the score and job text its recruiter sees, when either changed."""
    kept, resume_id, old, now = stored_score(resume, job), str(resume["_id"]), app.get("match") or {}, datetime.utcnow()
    fields = {k: v for k, v in portal_fields(job).items() if app.get(k) != v}
    update = {"$set": fields}
    if (old.get("key"), old.get("resume_id")) != (kept["key"], resume_id):
        fields["match"] = {**kept, "resume_id": resume_id, "at": now}
        if old.get("score") != kept["score"]:
            point = {"score": kept["score"], "resume_id": resume_id, "at": now}
            update["$push"] = {"score_history": {"$each": [point], "$slice": -MAX_SCORE_HISTORY}}
            app["score_history"] = (app.get("score_history") or [])[1 - MAX_SCORE_HISTORY:] + [point]
    if not fields:
        return
    applications_collection.update_one({"_id": app["_id"]}, update)
    app.update(fields)


def portal_fields(job: dict) -> dict:
    return {"title": job["title"][:200], "company": job["company"][:200], "description": job.get("description", ""),
            "location": job.get("location")}


def stage_change(status: str, now: datetime) -> dict:
    return {"$set": {"status": status, "updated_at": now}, "$push": {"status_history": {"status": status, "at": now}}}


def insert_application(user: dict, fields: dict) -> dict:
    """Stores a new tracked job, scored against the user's active resume. A job posted here is scored by follow_sent."""
    now = datetime.utcnow()
    doc = {"description": "", "url": None, "location": None, "source": None, "notes": "", **fields,
           "user_id": user["id"], "match": None, "score_history": [], "tailored": [],
           "status_history": [{"status": fields["status"], "at": now}], "created_at": now, "updated_at": now}
    update = {} if fields.get("job_id") else apply_score(doc, scoring_resume(user))
    if update:
        doc["match"] = update["$set"]["match"]
        doc["score_history"] = update["$push"]["score_history"]["$each"]
    doc["_id"] = applications_collection.insert_one(doc).inserted_id
    return doc


def track_portal_application(user: dict, job: dict, resume: Optional[dict] = None) -> None:
    """Puts a job the candidate applied to on the portal into their tracker; the stage then follows the recruiter."""
    job_id = str(job["_id"])
    if applications_collection.find_one({"user_id": user["id"], "job_id": job_id}, {"_id": 1}):
        return  # already tracked: sync_portal_stages moves it to Applied
    if applications_collection.count_documents({"user_id": user["id"]}) >= MAX_APPLICATIONS:
        return  # the application itself still goes through; only the tracker is full
    try:
        app = insert_application(user, {**portal_fields(job), "source": "portal", "job_id": job_id, "status": "applied",
                                        "decision": "pending"})
    except DuplicateKeyError:
        return  # a second click got here first
    if resume:  # without it, as in the backfill, the next sync_portal_stages adds the score
        follow_sent(app, resume, job)


def backfill_portal_applications(user: dict) -> None:
    """Once per user: portal applications made before the tracker followed them get added now."""
    if user.get("tracker_backfilled"):
        return
    applied = set()
    for r in resumes_collection.find({"user_id": user["id"]}, {"applied_jobs": 1}):
        applied |= set(r.get("applied_jobs", []))
    for job in jobs_collection.find({"_id": {"$in": [ObjectId(i) for i in applied if ObjectId.is_valid(i)]}},
                                    JOB_FIELDS):
        track_portal_application(user, job)
    users_collection.update_one({"_id": oid(user["id"])}, {"$set": {"tracker_backfilled": True}})


def sync_portal_stages(user: dict, apps: List[dict]) -> None:
    """Keeps each portal job's stage, score and text in line with what the recruiter sees, and the decision on the row.
    Only the recruiter moves these, until the job is deleted (see update_application)."""
    portal = [a for a in apps if a.get("job_id")]
    if not portal:
        return
    ids = [a["job_id"] for a in portal]
    decisions, sent = {}, {}
    for r in resumes_collection.find({"user_id": user["id"], "applied_jobs": {"$in": ids}}, {"live_job_cache": 0}):
        for jid in set(r.get("applied_jobs", [])) & set(ids):
            decisions[jid], sent[jid] = r.get("application_status", {}).get(jid, "pending"), r
    open_jobs = {str(j["_id"]): j for j in jobs_collection.find(
        {"_id": {"$in": [ObjectId(i) for i in ids if ObjectId.is_valid(i)]}}, JOB_FIELDS)}
    now = datetime.utcnow()
    for app in portal:
        jid = app["job_id"]
        app["job_closed"] = bool(open_jobs.get(jid, {}).get("closed_at"))  # for the page: no new applications, the decision still comes
        if jid in sent and jid in open_jobs:
            follow_sent(app, sent[jid], open_jobs[jid])
        decision = decisions.get(jid) or ("withdrawn" if jid in open_jobs else "closed")
        stage = STAGE_FOR_DECISION.get(decision)  # none for a closed job: it keeps its last stage
        if decision == app.get("decision") and stage in (None, app["status"]):
            continue
        update = {"$set": {}}
        if stage and stage != app["status"]:
            update = stage_change(stage, now)
            app["status"], app["updated_at"] = stage, now
        if decision == "closed":  # what the recruiter had decided stays on the row
            app["last_decision"] = update["$set"]["last_decision"] = app.get("decision")
        app["decision"] = update["$set"]["decision"] = decision
        applications_collection.update_one({"_id": app["_id"]}, update)


def public(app: dict, full: bool = False) -> dict:
    app = parse_mongo_id(dict(app))
    if not full:
        app.pop("tailored", None)
        app.pop("interview", None)
    return app


@router.get("/applications")
def list_applications(user: dict = Depends(current_user)):
    backfill_portal_applications(user)
    apps = list(applications_collection.find({"user_id": user["id"]}, {"tailored": 0, "interview": 0}))
    sync_portal_stages(user, apps)
    apps.sort(key=lambda a: a["updated_at"], reverse=True)
    counts = message_counts({"candidate_id": user["id"]}, "job_id", "recruiter")
    return [{**public(a), **counts.get(a.get("job_id"), NO_MESSAGES)} for a in apps]


@router.post("/applications", status_code=201)
def create_application(body: ApplicationCreate, user: dict = Depends(current_user)):
    dup = body.url and applications_collection.find_one({"user_id": user["id"], "url": body.url})
    if dup:
        # Applying to a job that was only saved moves it to Applied instead of failing.
        if body.status == "applied" and dup["status"] == "saved":
            applications_collection.update_one({"_id": dup["_id"]}, stage_change("applied", datetime.utcnow()))
            return public(applications_collection.find_one({"_id": dup["_id"]}, {"tailored": 0, "interview": 0}))
        raise HTTPException(status_code=409, detail="This job is already in your tracker")
    if applications_collection.count_documents({"user_id": user["id"]}) >= MAX_APPLICATIONS:
        raise HTTPException(status_code=400, detail=f"You can track up to {MAX_APPLICATIONS} jobs. Remove some old ones first.")
    try:
        return public(insert_application(user, body.model_dump()))
    except DuplicateKeyError:  # a second click saved the same link a moment earlier
        raise HTTPException(status_code=409, detail="This job is already in your tracker")


@router.get("/applications/{app_id}")
def get_application(app_id: str, user: dict = Depends(current_user)):
    return public(own_application(app_id, user), full=True)


@router.patch("/applications/{app_id}")
def update_application(app_id: str, body: ApplicationUpdate, user: dict = Depends(current_user)):
    app = own_application(app_id, user)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if sent_here(app):  # these follow the recruiter's job
        changes = {k: v for k, v in changes.items() if k not in ("title", "company", "description", "location")}
    if "interview_at" in body.model_fields_set and body.interview_at is None:
        changes["interview_at"] = None
    if body.interview_at and not 2000 <= body.interview_at.year <= 2100:  # a typo; the database cannot hold the most extreme ones
        raise HTTPException(status_code=422, detail="Check the interview date: the year must be between 2000 and 2100")
    # Once the recruiter deletes the job nobody else can move it, so the stage is the candidate's again.
    if app.get("job_id") and app.get("decision") != "closed" and changes.get("status", app["status"]) != app["status"]:
        raise HTTPException(status_code=403, detail="The recruiter sets the status of jobs you applied to on IntelliHire")
    if changes.get("url") and changes["url"] != app.get("url") and applications_collection.find_one(
            {"user_id": user["id"], "url": changes["url"], "_id": {"$ne": app["_id"]}}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="This job is already in your tracker")
    now = datetime.utcnow()
    update = {"$set": {**changes, "updated_at": now}}
    if changes.get("status") and changes["status"] != app["status"]:
        update["$push"] = {"status_history": {"status": changes["status"], "at": now}}
    try:
        applications_collection.update_one({"_id": app["_id"]}, update)
    except DuplicateKeyError:  # the same link was saved since the check above
        raise HTTPException(status_code=409, detail="This job is already in your tracker")

    if any(k in changes and changes[k] != app.get(k) for k in ("title", "description")):
        app = applications_collection.find_one({"_id": app["_id"]})
        # with no text or resume to compare, the old score would be about the old text
        applications_collection.update_one({"_id": app["_id"]}, apply_score(app, scoring_resume(user)) or {"$set": {"match": None}})
    return public(applications_collection.find_one({"_id": app["_id"]}))


@router.delete("/applications/{app_id}")
def delete_application(app_id: str, user: dict = Depends(current_user)):
    applications_collection.delete_one({"_id": own_application(app_id, user)["_id"]})
    return {"message": "Removed from your tracker"}


def rescore_all(user: dict) -> List[dict]:
    """Re-scores every active tracked job; returns each new score with the one it replaced (None if it had none).
    Not jobs applied to here: their recruiter still has the resume that was sent."""
    resume = scoring_resume(user)
    if not resume:
        return []
    apps = list(applications_collection.find({"user_id": user["id"]}, {"tailored": 0, "interview": 0}))
    sync_portal_stages(user, apps)  # so a job withdrawn a moment ago counts as the candidate's own again
    # shortcut: scores sequentially in one request; move to a background job if users track hundreds of jobs.
    changes = []
    for app in apps:
        update = {} if app["status"] == "rejected" or sent_here(app) else apply_score(app, resume)
        if update:
            applications_collection.update_one({"_id": app["_id"]}, update)
            changes.append({"id": str(app["_id"]), "title": app["title"], "company": app["company"],
                            "before": (app.get("match") or {}).get("score"), "after": update["$set"]["match"]["score"]})
    return changes


@router.post("/applications/rescore")
def rescore_applications(user: dict = Depends(current_user)):
    """Re-scores every tracked job against the user's active resume (run after uploading or choosing one), with how each moved."""
    if not active_resume(user["id"]):
        raise HTTPException(status_code=400, detail="Upload a resume first")
    changes = rescore_all(user)
    return {"updated": len(changes), "changes": changes}


def build_tailor_prompt(resume_text: str, title: str, company: str, description: str, missing: List[str]) -> str:
    return f"""You are an expert resume writer. Tailor this candidate's resume to one specific job.
Never invent experience, employers, degrees, numbers or skills the resume does not support. Only reword, reorder and emphasise what is there.

RESUME:
{resume_text}

JOB: {title} at {company}
JOB DESCRIPTION:
{description}

SKILLS THE MATCHER FOUND MISSING: {", ".join(missing) or "none"}

Return ONLY a JSON object with exactly these keys:
{{
  "summary": "<3-4 sentence professional summary aimed at this job>",
  "bullets": [{{"original": "<exact bullet from the resume>", "rewritten": "<stronger version aimed at this job>", "reason": "<one sentence why>"}}],
  "keywords_to_add": ["<job keyword the candidate genuinely has evidence for but does not mention>"],
  "cover_letter": "<cover letter of 180-260 words, 3-4 paragraphs separated by \\n\\n, no placeholders like [Your Name]>"
}}
Rules: 4-6 bullets; keywords_to_add may be empty; no markdown, no text outside the JSON."""


@router.post("/applications/{app_id}/tailor")
def tailor_application(app_id: str, user: dict = Depends(current_user)):
    app = own_application(app_id, user)
    if len(app.get("description", "").strip()) < 50:
        raise HTTPException(status_code=400, detail="Add the job description first (at least a few sentences)")
    resume = active_resume(user["id"])
    if not resume or not resume.get("extracted_text"):
        raise HTTPException(status_code=400, detail="Upload a resume first")

    missing = (app.get("match") or {}).get("missing_skills", [])
    with ai_quota(user):
        tailored = ai_json(build_tailor_prompt(resume["extracted_text"], app["title"], app["company"],
                                                 app["description"], missing), TailoredResume, temperature=0.4)
    version = {**tailored.model_dump(), "resume_id": str(resume["_id"]), "created_at": datetime.utcnow()}
    applications_collection.update_one({"_id": app["_id"]}, {
        "$push": {"tailored": {"$each": [version], "$slice": -MAX_TAILORED_VERSIONS}},
        "$set": {"updated_at": datetime.utcnow()},
    })
    return version


# ============== MOCK INTERVIEW ==============

INTERVIEW_QUESTIONS = 5


class InterviewQuestion(BaseModel):
    question: str
    focus: str  # the skill or theme it tests


class InterviewPlan(BaseModel):
    questions: List[InterviewQuestion] = Field(min_length=INTERVIEW_QUESTIONS, max_length=INTERVIEW_QUESTIONS)


class AnswerFeedback(BaseModel):
    score: int = Field(ge=0, le=10)
    strengths: List[str]
    improvements: List[str]
    sample_answer: str


class AnswerBody(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)


def build_interview_prompt(resume_text: str, title: str, company: str, description: str, missing: List[str]) -> str:
    return f"""You are an interviewer at {company} hiring for: {title}.
JOB DESCRIPTION:
{description[:4000]}

CANDIDATE RESUME:
{resume_text[:4000]}

SKILLS THE CANDIDATE SEEMS TO LACK: {", ".join(missing) or "none"}

Write exactly {INTERVIEW_QUESTIONS} interview questions for this candidate: 2 technical questions on the job's core skills,
1-2 questions probing the lacking skills, and 1-2 behavioural questions tied to their resume. Questions must be answerable in text in a few paragraphs.
Return ONLY a JSON object: {{"questions": [{{"question": "<question>", "focus": "<skill or theme, 1-3 words>"}}]}}"""


def build_answer_prompt(title: str, description: str, question: str, answer: str) -> str:
    return f"""You are a fair, specific interview coach. The candidate is interviewing for: {title}.
JOB DESCRIPTION (excerpt):
{description[:2500]}

QUESTION: {question}
CANDIDATE'S ANSWER: {answer}

Judge the answer as a hiring manager would. Be concrete and kind; quote their words when pointing out a problem.
Return ONLY a JSON object:
{{"score": <integer 0-10>, "strengths": ["<1-3 short points>"], "improvements": ["<1-3 short, actionable points>"],
  "sample_answer": "<a strong answer of 80-150 words that only uses experience the candidate mentioned or could plausibly have>"}}"""


@router.post("/applications/{app_id}/interview")
def start_interview(app_id: str, user: dict = Depends(current_user)):
    """Starts a new practice interview for this job (replaces the previous one)."""
    app = own_application(app_id, user)
    if len(app.get("description", "").strip()) < 50:
        raise HTTPException(status_code=400, detail="Add the job description first (at least a few sentences)")
    resume = active_resume(user["id"])
    missing = (app.get("match") or {}).get("missing_skills", [])
    with ai_quota(user):
        plan = ai_json(build_interview_prompt((resume or {}).get("extracted_text", ""), app["title"], app["company"],
                                                app["description"], missing), InterviewPlan, temperature=0.6)
    interview = {"questions": [{**q.model_dump(), "answer": None, "feedback": None} for q in plan.questions],
                 "created_at": datetime.utcnow()}
    applications_collection.update_one({"_id": app["_id"]}, {"$set": {"interview": interview}})
    return interview


@router.post("/applications/{app_id}/interview/{index}/answer")
def answer_interview(app_id: str, index: int, body: AnswerBody, user: dict = Depends(current_user)):
    """Feedback on one answer of the current practice interview."""
    app = own_application(app_id, user)
    questions = (app.get("interview") or {}).get("questions", [])
    if not 0 <= index < len(questions):
        raise HTTPException(status_code=404, detail="Question not found, start a new practice interview")
    with ai_quota(user):
        feedback = ai_json(build_answer_prompt(app["title"], app.get("description", ""), questions[index]["question"],
                                                 body.answer), AnswerFeedback, temperature=0.3)
    entry = {"answer": body.answer, "feedback": feedback.model_dump()}
    # Only into the interview it was asked in: a new one may have started while the AI was reading.
    if not applications_collection.update_one({"_id": app["_id"], "interview.created_at": app["interview"]["created_at"]}, {"$set": {
            f"interview.questions.{index}.answer": entry["answer"], f"interview.questions.{index}.feedback": entry["feedback"]}}).matched_count:
        raise HTTPException(status_code=409, detail="You started a new practice interview, so this answer was not kept.")
    return entry


# ============== MESSAGES ==============

MESSAGE_DAILY_LIMIT = 50  # per person, each way
MAX_MESSAGES = 200  # shown per conversation, newest
NO_MESSAGES = {"messages": 0, "unread": 0}


class MessageBody(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def conversation(job_id: str, candidate_id: str, reader: str) -> List[dict]:
    """What was written about one application, oldest first. Opening it marks what the other side wrote as read."""
    about = {"job_id": job_id, "candidate_id": candidate_id}
    found = list(messages_collection.find(about, {"_id": 0, "from": 1, "text": 1, "at": 1}).sort("at", -1).limit(MAX_MESSAGES))
    messages_collection.update_many({**about, "from": {"$ne": reader}, "read": False}, {"$set": {"read": True}})
    return found[::-1]


def add_message(job_id: str, candidate_id: str, sender: str, text: str) -> dict:
    message = {"from": sender, "text": text, "at": datetime.utcnow()}
    messages_collection.insert_one({**message, "job_id": job_id, "candidate_id": candidate_id, "read": False})
    return message


def message_counts(query: dict, by: str, other_side: str) -> dict:
    """{key: {messages, unread}} of the matching messages, grouped by the field `by`; unread are the other side's."""
    unread = {"$and": [{"$eq": ["$from", other_side]}, {"$eq": ["$read", False]}]}
    return {g["_id"]: {"messages": g["messages"], "unread": g["unread"]} for g in messages_collection.aggregate([
        {"$match": query}, {"$group": {"_id": f"${by}", "messages": {"$sum": 1}, "unread": {"$sum": {"$cond": [unread, 1, 0]}}}}])}


@router.get("/applications/{app_id}/messages")
def read_messages(app_id: str, user: dict = Depends(current_user)):
    app = own_application(app_id, user)
    return conversation(app["job_id"], user["id"], "candidate") if app.get("job_id") else []


@router.post("/applications/{app_id}/messages", status_code=201)
def reply_to_recruiter(app_id: str, body: MessageBody, user: dict = Depends(current_user)):
    """The candidate's answer to a recruiter who wrote to them. It stays on the site: the recruiter sees it on the
    dashboard and as a count in their summary email."""
    job_id = own_application(app_id, user).get("job_id")
    if not job_id or not messages_collection.find_one({"job_id": job_id, "candidate_id": user["id"], "from": "recruiter"}, {"_id": 1}):
        raise HTTPException(status_code=403, detail="You can reply once the recruiter has written to you.")
    if not resumes_collection.find_one({"user_id": user["id"], "applied_jobs": job_id}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="You withdrew this application, so the recruiter can no longer get your messages.")
    with daily_caps([(f"msg:{user['id']}", MESSAGE_DAILY_LIMIT, f"Daily message limit reached ({MESSAGE_DAILY_LIMIT}). It resets at midnight UTC.")]):
        return add_message(job_id, user["id"], "candidate", body.message)
