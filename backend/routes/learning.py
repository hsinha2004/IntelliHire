"""Learning plan: the skills the candidate's target jobs ask for most, with a free study plan for each
and a "learned" switch that counts the skill in match scores."""
from collections import Counter
from datetime import datetime
from typing import List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (active_resume, ai_quota, applications_collection, current_user, db, ai_json, oid, resumes_collection,
                  users_collection)
from nlp import DOMAIN_SKILLS
from routes.applications import rescore_all

router = APIRouter()
learning_cache = db["learning_cache"]
PLAN_VERSION = 1  # bump when the prompt changes, so old cached plans are regenerated
MAX_SKILLS = 12
MAX_LEARNED = 100  # every learned skill joins every match score, so an endless list would stall scoring


class Resource(BaseModel):
    title: str
    kind: Literal["course", "docs", "video", "book", "tutorial", "practice"]


class Project(BaseModel):
    title: str
    description: str


class SkillPlan(BaseModel):
    why: str
    steps: List[str] = Field(min_length=2, max_length=6)
    resources: List[Resource] = Field(min_length=1, max_length=5)
    project: Project


# The skill goes in the body, not the URL: names like "ci/cd" would split the path.
class SkillBody(BaseModel):
    skill: str = Field(min_length=1, max_length=60)


class LearnedBody(SkillBody):
    learned: bool


def clean_skill(skill: str) -> str:
    skill = skill.strip().lower()
    if not skill:
        raise HTTPException(status_code=400, detail="Skill name is empty")
    return skill


def build_plan_prompt(skill: str) -> str:
    return f"""You are a senior engineer mentoring a fresher who wants to learn "{skill}" well enough to get hired.
Return ONLY a JSON object:
{{"why": "<one sentence on why employers ask for {skill}>",
  "steps": ["<3-5 short, ordered learning steps>"],
  "resources": [{{"title": "<a well-known FREE resource that really exists, named precisely, e.g. 'freeCodeCamp: Docker for Beginners' or 'PostgreSQL official tutorial'>", "kind": "course|docs|video|book|tutorial|practice"}}],
  "project": {{"title": "<small portfolio project>", "description": "<2-3 sentences: what to build in a weekend that proves {skill}>"}}}}
Give 2-4 resources. Never invent URLs; names only."""


@router.get("/learning-plan")
def get_learning_plan(user: dict = Depends(current_user)):
    """Missing skills across the user's active tracked jobs, most wanted first (resume gaps when nothing is tracked)."""
    counts, source = Counter(), "resume"
    for app in applications_collection.find({"user_id": user["id"], "status": {"$ne": "rejected"}, "match": {"$ne": None}},
                                            {"match.missing_skills": 1}):
        counts.update(set(app["match"].get("missing_skills", [])))
        source = "tracker"  # also when those jobs miss nothing: then there is nothing to learn, and nothing to guess
    if source == "resume":
        counts.update({s: 0 for s in (active_resume(user["id"]) or {}).get("skill_gaps", [])})

    learned = user.get("learned_skills", [])
    skills = [s for s, _ in counts.most_common(MAX_SKILLS)]
    skills += [s for s in learned if s not in skills]  # learned skills stop being "missing" but stay visible
    plans = {d["_id"].split("|", 1)[1]: d["plan"] for d in learning_cache.find({"_id": {"$in": [f"v{PLAN_VERSION}|{s}" for s in skills]}})}
    return {
        "source": source,
        "skills": [{"skill": s, "jobs": counts.get(s, 0), "learned": s in learned, "plan": plans.get(s),
                    # the kind of role that asks for it, to say why a resume-based suggestion was made
                    "domain": next((d for d, members in DOMAIN_SKILLS.items() if s in members), None)} for s in skills],
    }


@router.post("/learning-plan/plan")
def make_skill_plan(body: SkillBody, user: dict = Depends(current_user)):
    """Study plan for one skill. Plans are the same for everyone, so they are cached and cost one AI call per skill."""
    skill = clean_skill(body.skill)
    key = f"v{PLAN_VERSION}|{skill}"
    cached = learning_cache.find_one({"_id": key})
    if cached:
        return cached["plan"]
    with ai_quota(user):
        plan = ai_json(build_plan_prompt(skill), SkillPlan, temperature=0.3).model_dump()
    learning_cache.replace_one({"_id": key}, {"plan": plan, "created_at": datetime.utcnow()}, upsert=True)
    return plan


@router.put("/learning-plan/learned")
def set_learned(body: LearnedBody, user: dict = Depends(current_user)):
    """Marks a skill as learned (or not) and re-scores the tracker with it."""
    skill = clean_skill(body.skill)
    if body.learned and skill not in user.get("learned_skills", []) and len(user.get("learned_skills", [])) >= MAX_LEARNED:
        raise HTTPException(status_code=400, detail=f"You can mark up to {MAX_LEARNED} skills as learned. Unmark some first.")
    op = "$addToSet" if body.learned else "$pull"
    users_collection.update_one({"_id": oid(user["id"])}, {op: {"learned_skills": skill}})
    # saved live jobs were scored without this change; drop only their age so the weekly email keeps the location
    resumes_collection.update_many({"user_id": user["id"]}, {"$unset": {"live_job_cache.cached_at": ""}})
    learned = set(user.get("learned_skills", []))
    learned = learned | {skill} if body.learned else learned - {skill}
    return {"learned": body.learned, "rescored": len(rescore_all({**user, "learned_skills": sorted(learned)}))}
