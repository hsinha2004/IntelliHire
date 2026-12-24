"""Reads the skills of every stored resume and job again, and scores tracked jobs again, after the skill list or its
matching rules changed (skills_config.json, or the word rules in nlp.py), since stored data keeps what the old rules found.
Server:  docker exec intellihire-backend-1 python -m scripts.recheck_skill < /dev/null
(`docker compose exec -T` from the Instance Connect terminal stopped without running it.)
Also bump SCORE_VERSION (routes/applications.py) and CACHE_VERSION (routes/live_jobs.py) in the same change."""
import os

from core import jobs_collection, parse_mongo_id, resumes_collection, users_collection
from nlp import ALL_SKILLS, KEPT_TEXT_CHARS, nlp_pipeline
from routes.applications import rescore_all


def recheck() -> dict:
    """Returns how many of each were changed."""
    find = lambda text: set(nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text)))
    known = lambda names: {k for n in names or [] for k in ([n] if n in ALL_SKILLS else find(n))}  # a skill merged into another one
    resumes = 0
    for r in list(resumes_collection.find({"extracted_text": {"$gt": ""}}, {"extracted_text": 1, "skills": 1, "skill_strength": 1, "file_path": 1})):
        text, old = r["extracted_text"], set(r.get("skills") or [])
        if r.get("file_path") and os.path.exists(r["file_path"]):  # read again: the stored text was made with the old rules too
            pdf = nlp_pipeline.read_pdf(r["file_path"])
            if pdf["text"].strip() and not pdf["scans"]:  # a scan would need slow OCR, and its text stays the same
                text = pdf["text"]
        # Only the start of a long CV is stored, so a skill missing from it may be on a later page: keep it.
        skills = set(nlp_pipeline.resume_skills(text)) | (known(old) if len(text) == KEPT_TEXT_CHARS else set())
        if skills != old or text[:KEPT_TEXT_CHARS] != r["extracted_text"]:
            update = {"skills": sorted(skills), "extracted_text": text[:KEPT_TEXT_CHARS]}
            if "skill_strength" in r:  # not on CVs a recruiter uploaded
                new = nlp_pipeline.calculate_skill_strength(text, sorted(skills - old))
                update["skill_strength"] = {**{k: v for k, v in r["skill_strength"].items() if k in skills}, **new}
                update["skill_gaps"] = nlp_pipeline.get_skill_recommendations(sorted(skills))
            # and the scores made from the old skills: one could have been stored since the deploy
            resumes_collection.update_one({"_id": r["_id"]}, {"$set": update, "$unset": {"job_scores": ""}})
            resumes += 1
    jobs = 0
    for j in list(jobs_collection.find({}, {"title": 1, "description": 1, "required_skills": 1, "must_have_skills": 1})):
        skills = find(f"{j.get('title', '')} {j.get('description', '')}")
        must = known(j.get("must_have_skills")) & skills
        if skills != set(j.get("required_skills") or []) or must != set(j.get("must_have_skills") or []):
            jobs_collection.update_one({"_id": j["_id"]}, {"$set": {"required_skills": sorted(skills), "must_have_skills": sorted(must)}})
            jobs += 1
    users = list(users_collection.find({"role": "candidate"}))
    for u in users:
        if (learned := known(u.get("learned_skills"))) != set(u.get("learned_skills") or []):
            u["learned_skills"] = sorted(learned)
            users_collection.update_one({"_id": u["_id"]}, {"$set": {"learned_skills": u["learned_skills"]}})
    return {"resumes": resumes, "jobs": jobs, "tracked_jobs_rescored": sum(len(rescore_all(parse_mongo_id(u))) for u in users)}


if __name__ == "__main__":
    print(recheck())
