"""Re-checks skills on stored resumes, jobs and tracker scores after its matching rule changed in nlp.py
(UNAMBIGUOUS_FORMS, EMPLOYERS), since stored data keeps the skills found under the old rule.
Server:  docker exec intellihire-backend-1 python -m scripts.recheck_skill less spring "machine learning" < /dev/null
(`docker compose exec -T` from the Instance Connect terminal stopped without running it.)
Also bump SCORE_VERSION (routes/applications.py) and CACHE_VERSION (routes/live_jobs.py) in the same change."""
import sys

from bson import ObjectId

from core import applications_collection, jobs_collection, parse_mongo_id, resumes_collection, users_collection
from nlp import nlp_pipeline
from routes.applications import rescore_all


def recheck(skill: str) -> dict:
    """Drops `skill` wherever the current rule no longer finds it; returns how many of each were changed."""
    skill = skill.strip().lower()
    has = lambda text: skill in nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text or ""))
    resumes = 0
    for r in resumes_collection.find({"skills": skill}, {"extracted_text": 1, "skill_strength": 1}):
        if not has(r.get("extracted_text")):  # the saved text, as read_resume_pdf stored it
            update = {"$pull": {"skills": skill}}
            if "skill_strength" in r:  # a whole-dict $set: skills such as ".net" cannot be a field path
                update["$set"] = {"skill_strength": {k: v for k, v in r["skill_strength"].items() if k != skill}}
            resumes_collection.update_one({"_id": r["_id"]}, update)
            resumes += 1
    jobs = 0
    for j in jobs_collection.find({"required_skills": skill}, {"title": 1, "description": 1}):
        if not has(f"{j.get('title', '')} {j.get('description', '')}"):
            jobs_collection.update_one({"_id": j["_id"]}, {"$pull": {"required_skills": skill}})
            jobs += 1
    # Tracker scores name the skill as matched or missing: score those users' jobs again under the new rule.
    users = applications_collection.distinct("user_id", {"$or": [{"match.missing_skills": skill}, {"match.matched_skills": skill}]})
    rescored = 0
    for uid in users:
        user = users_collection.find_one({"_id": ObjectId(uid)}) if ObjectId.is_valid(uid) else None
        if user:
            rescored += len(rescore_all(parse_mongo_id(user)))
    return {"resumes": resumes, "jobs": jobs, "tracked_jobs_rescored": rescored}


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(name, recheck(name))
