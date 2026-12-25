"""API tests against a real MongoDB, using the throwaway `intellihire_test` database.
Local: `docker run -d -p 27017:27017 mongo:7`, then `python -m pytest` from backend/. Skipped when no MongoDB answers."""
import asyncio
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017/?serverSelectionTimeoutMS=1500")
DB = os.environ.get("TEST_DB", "intellihire_test")  # another name lets two halves run side by side
os.environ["MONGO_DB"] = DB

import pymupdf as fitz  # noqa: E402
import pytest  # noqa: E402
from pymongo import MongoClient  # noqa: E402

try:
    MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=1500).admin.command("ping")
except Exception:
    if os.environ.get("CI"):  # there a missing database is a broken check, not a reason to pass
        raise
    pytest.skip("MongoDB is not reachable", allow_module_level=True)

from fastapi.testclient import TestClient  # noqa: E402

import core  # noqa: E402
import main  # noqa: E402
import nlp  # noqa: E402
import httpx  # noqa: E402

from routes import applications, auth, digest, jobs, learning, live_jobs, resumes  # noqa: E402

jobs.STATUS_EMAIL_DELAY = 0  # tests do not wait out the undo window

api = TestClient(main.app)
JOB = ("We are hiring a backend engineer to build Python APIs with Docker and PostgreSQL on AWS. "
       "You will design services, write tests and work with Kubernetes in production.")


@pytest.fixture(autouse=True, scope="module")
def clean_db(tmp_path_factory):
    uploads = tmp_path_factory.mktemp("server") / "uploads"  # not among the real CVs in backend/uploads
    uploads.mkdir()
    core.UPLOAD_DIR = nlp.UPLOAD_DIR = uploads.as_posix()
    core.client.drop_database(DB)
    core.create_indexes()  # the drop removed the ones made at import
    yield
    core.client.drop_database(DB)


def sign_up(email, role="candidate"):
    """Submits sign-up and returns the emailed text."""
    sent = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(auth, "email_configured", lambda: True)
        mp.setattr(auth, "send_email", lambda to, subject, body: sent.append(body))
        r = api.post("/api/auth/register", json={"email": email, "name": "Test", "role": role})
    assert r.status_code == 200, r.text
    assert r.json() == auth.SIGN_UP_SENT
    return sent[0] if sent else None


def register(email, role="candidate", approved=True):
    token = sign_up(email, role).split("token=")[1].split()[0]
    r = api.post("/api/auth/confirm-sign-up", json={"token": token, "password": "secret123"})
    assert r.status_code == 200, r.text
    if role == "recruiter" and approved:  # what ops/approve-recruiter.sh does
        core.users_collection.update_one({"email": email}, {"$set": {"approved": True}})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def upload_resume(headers, text):
    doc = fitz.open()
    doc.new_page().insert_text((50, 72), text)
    r = api.post("/api/upload-resume/", headers=headers, files={"file": ("cv.pdf", doc.tobytes(), "application/pdf")})
    assert r.status_code == 200, r.text
    return r.json()["resume_id"]


def test_tracker_crud_and_ownership(monkeypatch):
    me, other = register("a@test.dev"), register("b@test.dev")
    r = api.post("/api/applications", headers=me, json={"title": "Backend Engineer", "company": "Acme", "url": "https://x.dev/1"})
    assert r.status_code == 201 and r.json()["match"] is None  # no resume yet, nothing to score
    app_id = r.json()["id"]

    assert api.post("/api/applications", headers=me, json={"title": "Dup", "company": "Acme", "url": "https://x.dev/1"}).status_code == 409

    class MissesCheck:  # a double-click: the second request checks before the first one has saved
        def __getattr__(self, name): return getattr(core.applications_collection, name)
        def find_one(self, *a, **k): return None
    with monkeypatch.context() as m:
        m.setattr(applications, "applications_collection", MissesCheck())
        assert api.post("/api/applications", headers=me, json={"title": "Dup", "company": "Acme", "url": "https://x.dev/1"}).status_code == 409
    second = api.post("/api/applications", headers=me, json={"title": "Two", "company": "Acme", "url": "https://x.dev/2"}).json()["id"]
    assert api.patch(f"/api/applications/{second}", headers=me, json={"url": "https://x.dev/1"}).status_code == 409
    assert api.patch(f"/api/applications/{second}", headers=me, json={"url": "https://x.dev/2"}).status_code == 200
    api.delete(f"/api/applications/{second}", headers=me)

    r = api.patch(f"/api/applications/{app_id}", headers=me, json={"status": "applied", "notes": "Sent via referral"})
    assert r.json()["status"] == "applied"
    assert [h["status"] for h in r.json()["status_history"]] == ["saved", "applied"]
    assert api.patch(f"/api/applications/{app_id}", headers=me, json={"status": "hired"}).status_code == 422

    # Another user can neither see nor change it.
    assert api.get("/api/applications", headers=other).json() == []
    assert api.patch(f"/api/applications/{app_id}", headers=other, json={"status": "offer"}).status_code == 404
    assert api.delete(f"/api/applications/{app_id}", headers=other).status_code == 404

    assert api.delete(f"/api/applications/{app_id}", headers=me).status_code == 200
    assert api.get("/api/applications", headers=me).json() == []

    monkeypatch.setattr(applications, "MAX_APPLICATIONS", 1)
    assert api.post("/api/applications", headers=me, json={"title": "A", "company": "B"}).status_code == 201
    assert api.post("/api/applications", headers=me, json={"title": "C", "company": "D"}).status_code == 400

    # javascript: links would run code when clicked
    assert api.post("/api/applications", headers=me, json={"title": "X", "company": "Y", "url": "javascript:alert(1)"}).status_code == 422


def test_scoring_history_and_tailoring(monkeypatch):
    me = register("c@test.dev")
    upload_resume(me, "Jane Doe Backend Engineer. Built Python and Docker services on AWS.")
    r = api.post("/api/applications", headers=me, json={"title": "Backend Engineer", "company": "Acme", "description": JOB})
    app = r.json()
    assert app["match"]["score"] > 0 and len(app["score_history"]) == 1
    assert "postgresql" in app["match"]["missing_skills"]

    upload_resume(me, "Jane Doe Backend Engineer. Python, Docker, Kubernetes, PostgreSQL and AWS in production.")
    moved = api.post("/api/applications/rescore", headers=me).json()
    assert moved["updated"] == 1 and moved["changes"][0]["id"] == app["id"]
    assert moved["changes"][0]["before"] == app["match"]["score"] < moved["changes"][0]["after"]  # what the new resume changed
    history = api.get(f"/api/applications/{app['id']}", headers=me).json()["score_history"]
    assert len(history) == 2 and history[1]["score"] > history[0]["score"]
    # saving notes with the same description must not add a score point
    api.patch(f"/api/applications/{app['id']}", headers=me, json={"notes": "n", "description": JOB})
    assert len(api.get(f"/api/applications/{app['id']}", headers=me).json()["score_history"]) == 2

    # without a description there is nothing to score: not the old score either
    assert api.patch(f"/api/applications/{app['id']}", headers=me, json={"description": ""}).json()["match"] is None
    assert api.patch(f"/api/applications/{app['id']}", headers=me, json={"description": JOB}).json()["match"]["score"] == history[1]["score"]

    # An interview date can be set and cleared again
    r = api.patch(f"/api/applications/{app['id']}", headers=me, json={"interview_at": "2027-01-05T10:30:00Z"})
    assert r.json()["interview_at"].startswith("2027-01-05T10:30")
    assert api.patch(f"/api/applications/{app['id']}", headers=me, json={"interview_at": None}).json()["interview_at"] is None
    assert api.patch(f"/api/applications/{app['id']}", headers=me, json={"interview_at": "soon"}).status_code == 422

    fake = applications.TailoredResume(summary="s", bullets=[], keywords_to_add=[], cover_letter="c")
    monkeypatch.setattr(applications, "ai_json", lambda *a, **k: fake)
    monkeypatch.setattr(core, "AI_DAILY_LIMIT", 6)
    for _ in range(6):
        assert api.post(f"/api/applications/{app['id']}/tailor", headers=me).status_code == 200
    assert len(api.get(f"/api/applications/{app['id']}", headers=me).json()["tailored"]) == applications.MAX_TAILORED_VERSIONS
    assert "tailored" not in api.get("/api/applications", headers=me).json()[0]  # list stays light
    assert api.post(f"/api/applications/{app['id']}/tailor", headers=me).status_code == 429  # daily cap

    # A failed generation does not use up the quota.
    def broken(*a, **k):
        raise core.HTTPException(status_code=502, detail="down")
    monkeypatch.setattr(applications, "ai_json", broken)
    monkeypatch.setattr(core, "AI_DAILY_LIMIT", 8)
    for _ in range(3):
        assert api.post(f"/api/applications/{app['id']}/tailor", headers=me).status_code == 502
    monkeypatch.setattr(applications, "ai_json", lambda *a, **k: fake)
    assert api.post(f"/api/applications/{app['id']}/tailor", headers=me).status_code == 200


def test_resume_pdf_only_for_owner_and_recruiters_it_applied_to(monkeypatch):
    cand = register("e@test.dev")
    rec_a, rec_b = register("ra@test.dev", "recruiter"), register("rb@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Jane Doe Python developer.")
    job = api.post("/api/jobs/", headers=rec_a, json={"title": "Dev", "company": "A", "description": "Python developer"}).json()

    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=cand).status_code == 200
    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=rec_a).status_code == 404  # not applied yet
    api.post(f"/api/resumes/{resume_id}/apply/{job['job_id']}", headers=cand)
    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=rec_a).status_code == 200
    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=rec_b).status_code == 404

    # A PDF lost from disk still opens as the text read from it.
    os.remove(core.resumes_collection.find_one({"_id": core.ObjectId(resume_id)})["file_path"])
    r = api.get(f"/api/resumes/{resume_id}/pdf", headers=rec_a)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain") and "Jane Doe" in r.text

    # Uploads stop before one account or a nearly full disk can take the server down.
    monkeypatch.setattr(resumes, "MAX_RESUMES", 1)
    doc = fitz.open()
    doc.new_page()
    assert api.post("/api/upload-resume/", headers=cand, files={"file": ("cv.pdf", doc.tobytes())}).status_code == 400
    monkeypatch.setattr(resumes, "MAX_RESUMES", 20)
    monkeypatch.setattr(core, "MIN_FREE_DISK_BYTES", 10**18)
    assert api.post("/api/upload-resume/", headers=cand, files={"file": ("cv.pdf", doc.tobytes())}).status_code == 507

    # Job text is capped so one posting cannot stall scoring for everyone.
    huge = {"title": "Dev", "company": "A", "description": "x " * 20000}
    assert api.post("/api/jobs/", headers=rec_a, json=huge).status_code == 422


def test_recruiter_decision_survives_reapply(monkeypatch):
    cand, rec = register("g@test.dev"), register("rg@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Python developer.")
    job_id = api.post("/api/jobs/", headers=rec, json={"title": "Dev", "company": "A", "description": "Python developer"}).json()["job_id"]
    assert api.get("/api/jobs/", headers=rec).json()[0]["created_at"]
    gaps = api.post(f"/api/resumes/{resume_id}/skill-gaps", headers=cand, json={"job_description": JOB}).json()["missing_skills"]
    assert "docker" in [s.lower() for s in gaps] and "python" not in [s.lower() for s in gaps]
    asks = lambda text: api.post(f"/api/resumes/{resume_id}/skill-gaps", headers=cand, json={"job_description": text}).json()
    assert asks("Python developer") == {"missing_skills": [], "asked": 1}
    assert asks("Shop assistant for a small store") == {"missing_skills": [], "asked": 0}  # not "you have every skill"

    api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand)
    assert api.put(f"/api/jobs/{job_id}/candidates/{resume_id}/status", headers=rec, json={"status": "rejected"}).status_code == 200
    api.post(f"/api/resumes/{resume_id}/withdraw/{job_id}", headers=cand)
    api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand)
    assert core.resumes_collection.find_one({"_id": core.oid(resume_id)})["application_status"][job_id] == "rejected"

    # One application per candidate: a newer resume cannot apply again or wipe the decision.
    newer = upload_resume(cand, "Python developer, now with Docker.")
    assert api.post(f"/api/resumes/{newer}/apply/{job_id}", headers=cand).status_code == 409
    assert api.delete(f"/api/resumes/{resume_id}", headers=cand).status_code == 409  # would silently withdraw it
    api.post(f"/api/resumes/{newer}/withdraw/{job_id}", headers=cand)  # withdraws whichever resume applied
    assert job_id not in core.resumes_collection.find_one({"_id": core.oid(resume_id)})["applied_jobs"]
    assert api.post(f"/api/resumes/{newer}/apply/{job_id}", headers=cand).json()["status"] == "rejected"

    # The newest decision and its note come back with an older resume too, even once the one that was sent is deleted.
    api.put(f"/api/jobs/{job_id}/candidates/{newer}/status", headers=rec, json={"status": "shortlisted"})
    api.put(f"/api/jobs/{job_id}/candidates/{newer}/note", headers=rec, json={"note": "Call back in May"})
    api.post(f"/api/resumes/{newer}/withdraw/{job_id}", headers=cand)
    pdf_path = core.resumes_collection.find_one({"_id": core.oid(newer)})["file_path"]
    assert api.delete(f"/api/resumes/{newer}", headers=cand).status_code == 200  # nothing active on it any more
    assert not os.path.exists(pdf_path) and api.get(f"/api/resumes/{newer}", headers=cand).status_code == 404
    assert api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand).json()["status"] == "shortlisted"
    back = api.get(f"/api/jobs/{job_id}/candidates", headers=rec).json()["candidates"]
    assert [(c["resume_id"], c["status"], c["note"]) for c in back] == [(resume_id, "shortlisted", "Call back in May")]
    assert "Call back" not in api.get("/api/users/me", headers=cand).text + api.get("/api/applications", headers=cand).text

    # Recruiter uploads are capped like candidate uploads, so one account cannot fill the disk.
    from routes import jobs
    monkeypatch.setattr(jobs, "MAX_UPLOADS_PER_JOB", 0)
    doc = fitz.open()
    doc.new_page()
    pdf = ("cv.pdf", doc.tobytes(), "application/pdf")
    assert api.post(f"/api/jobs/{job_id}/upload-candidates", headers=rec, files={"files": pdf}).status_code == 400


def test_resumes_sent_at_the_same_moment_make_one_application(monkeypatch):
    emails = []
    monkeypatch.setattr(resumes, "notify", lambda *a, **k: emails.append(a))
    me, boss = register("twice@test.dev"), register("twice-boss@test.dev", "recruiter")
    job = api.post("/api/jobs/", headers=boss, json={"title": "Backend Engineer", "company": "Acme", "description": JOB}).json()["job_id"]
    uid = str(core.users_collection.find_one({"email": "twice@test.dev"})["_id"])
    cvs = core.resumes_collection.insert_many([{"user_id": uid, "skills": ["python"], "applied_jobs": []} for _ in range(6)]).inserted_ids
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda cv: api.post(f"/api/resumes/{cv}/apply/{job}", headers=me).status_code, cvs))
    assert sorted(codes) == [200] + [409] * 5
    assert core.resumes_collection.count_documents({"applied_jobs": job}) == 1 and len(emails) == 1  # only to the candidate
    # withdrawing frees the job for any resume again
    assert api.post(f"/api/resumes/{cvs[0]}/withdraw/{job}", headers=me).status_code == 200
    assert api.post(f"/api/resumes/{cvs[5]}/apply/{job}", headers=me).status_code == 200


def test_broken_text_and_impossible_dates_are_refused_without_a_crash():
    me = register("broken@test.dev")
    app_id = api.post("/api/applications", headers=me, json={"title": "Dev", "company": "Acme"}).json()["id"]
    half = '"x\\ud83d"'  # half an emoji, as JavaScript sends it after cutting a text
    for method, path, body in [
        ("POST", "/api/applications", '{"title": %s, "company": "Acme"}' % half),
        ("PATCH", f"/api/applications/{app_id}", '{"notes": %s}' % half),
        ("POST", "/api/auth/register", '{"email": "half@test.dev", "name": %s}' % half),
        ("POST", "/api/auth/forgot-password", '{"email": %s}' % half),
    ]:
        r = api.request(method, path, headers={**me, "Content-Type": "application/json"}, content=body)
        assert r.status_code == 422 and r.json()["detail"][0]["msg"], path
        assert "input" not in r.json()["detail"][0]  # what was typed, such as a password, is not sent back
    path = f"/api/applications/{app_id}"
    for when in ("9999-12-31T23:59:00-05:00", "0001-01-01T00:00:00+05:30", "0202-01-01T10:00:00Z"):
        r = api.patch(path, headers=me, json={"interview_at": when})
        assert r.status_code == 422 and "year" in r.json()["detail"], when
    assert api.patch(path, headers=me, json={"interview_at": "2027-01-05T10:00:00+05:30"}).json()["interview_at"].startswith("2027-01-05T04:30")


def test_recruiters_only_see_their_own_jobs():
    cand, rec_a, rec_b = register("k@test.dev"), register("rk@test.dev", "recruiter"), register("rk2@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Python developer.")
    job_id = api.post("/api/jobs/", headers=rec_a, json={"title": "Dev", "company": "A", "description": "Python developer"}).json()["job_id"]
    api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand)
    doc = fitz.open()
    doc.new_page()

    counted = lambda: [j["candidates_count"] for j in api.get("/api/jobs/", headers=rec_a).json()]
    assert counted() == [1]
    api.put(f"/api/jobs/{job_id}/candidates/{resume_id}/status", headers=rec_a, json={"status": "rejected"})
    assert counted() == [0]  # rejected people are not waiting
    api.put(f"/api/jobs/{job_id}/candidates/{resume_id}/status", headers=rec_a, json={"status": "pending"})

    # One uploaded CV can be deleted; an applicant's cannot, and nobody else's recruiter may.
    cv = fitz.open()
    cv.new_page().insert_text((50, 72), "Python developer uploaded by the recruiter, with SQL.")
    added = api.post(f"/api/jobs/{job_id}/upload-candidates", headers=rec_a,
                     files={"files": ("cv.pdf", cv.tobytes(), "application/pdf")}).json()["inserted_ids"][0]
    path = core.resumes_collection.find_one({"_id": core.oid(added)})["file_path"]
    assert counted() == [2]
    assert api.delete(f"/api/jobs/{job_id}/candidates/{added}", headers=rec_b).status_code == 404
    assert api.delete(f"/api/jobs/{job_id}/candidates/{resume_id}", headers=rec_a).status_code == 404
    assert api.delete(f"/api/jobs/{job_id}/candidates/{added}", headers=rec_a).status_code == 200
    assert counted() == [1] and not os.path.exists(path)

    for empty in ({"title": "   "}, {"company": " "}, {"description": "\n "}):
        assert api.put(f"/api/jobs/{job_id}", headers=rec_a, json=empty).status_code == 422
        assert api.post("/api/jobs/", headers=rec_a, json={"title": "Dev", "company": "A", "description": "Python", **empty}).status_code == 422

    assert api.get("/api/jobs/", headers=cand).status_code == 403
    assert api.get(f"/api/jobs/{job_id}/candidates", headers=rec_b).status_code == 404
    assert api.put(f"/api/jobs/{job_id}/candidates/{resume_id}/status", headers=rec_b, json={"status": "accepted"}).status_code == 404
    assert api.post(f"/api/jobs/{job_id}/upload-candidates", headers=rec_b, files={"files": ("cv.pdf", doc.tobytes())}).status_code == 404
    assert api.delete(f"/api/jobs/{job_id}", headers=rec_b).status_code == 404
    assert [c["resume_id"] for c in api.get(f"/api/jobs/{job_id}/candidates", headers=rec_a).json()["candidates"]] == [resume_id]


def test_recruiter_and_candidate_see_the_same_score():
    cand, rec = register("same@test.dev"), register("rsame@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Python developer. Built React apps.")
    job = api.post("/api/jobs/", headers=rec, json={"title": "React Developer", "company": "A",
                                                     "description": "Build user interfaces with JavaScript and CSS."}).json()
    assert "react" in job["required_skills"]  # the title counts, as it does in the candidate's tracker
    api.post(f"/api/resumes/{resume_id}/apply/{job['job_id']}", headers=cand)
    seen_by_recruiter = api.get(f"/api/jobs/{job['job_id']}/candidates", headers=rec).json()["candidates"][0]
    tracked = next(a for a in api.get("/api/applications", headers=cand).json() if a.get("job_id") == job["job_id"])
    assert seen_by_recruiter["similarity_score"] == tracked["match"]["score"]
    assert seen_by_recruiter["missing_skills"] == tracked["match"]["missing_skills"]
    assert seen_by_recruiter["name"] == "Test"  # the applicant's account name, not just a resume id

    # A better resume, a learned skill and an edited job: the candidate still sees what the recruiter sees.
    open_job = api.post("/api/jobs/", headers=rec, json={"title": "Web Developer", "company": "A", "description": "JavaScript, CSS and Docker."}).json()
    board = lambda job_id, rid: next(j for j in api.get(f"/api/resumes/{rid}/recommendations", headers=cand).json()["recommendations"]
                                     if j["job_id"] == job_id)["similarity_score"]
    row = lambda: next(a for a in api.get("/api/applications", headers=cand).json() if a.get("job_id") == job["job_id"])
    theirs = lambda: api.get(f"/api/jobs/{job['job_id']}/candidates", headers=rec).json()["candidates"][0]["similarity_score"]
    before = board(open_job["job_id"], resume_id)
    newer = upload_resume(cand, "React developer. JavaScript, CSS, Docker and TypeScript user interfaces.")
    assert api.post("/api/applications/rescore", headers=cand).json()["changes"] == []  # the sent resume did not change
    api.put("/api/learning-plan/learned", headers=cand, json={"skill": "css", "learned": True})
    assert row()["match"]["score"] == theirs() == board(job["job_id"], newer) == seen_by_recruiter["similarity_score"]
    assert board(open_job["job_id"], resume_id) > before  # a job not applied to counts the learned skill
    api.put(f"/api/jobs/{job['job_id']}", headers=rec, json={"description": "Java and Oracle services for a bank."})
    now = row()
    assert now["match"]["score"] == theirs() != seen_by_recruiter["similarity_score"]
    assert now["description"].startswith("Java and Oracle") and len(now["score_history"]) == 2
    # Withdrawn, it is just a tracked job again, scored with the latest resume
    api.post(f"/api/resumes/{resume_id}/withdraw/{job['job_id']}", headers=cand)
    row()
    assert [c["title"] for c in api.post("/api/applications/rescore", headers=cand).json()["changes"]] == ["React Developer"]


def test_unapproved_recruiters_cannot_reach_candidates():
    cand, rec = register("u@test.dev"), register("ru@test.dev", "recruiter", approved=False)
    resume_id = upload_resume(cand, "Python developer.")
    post = lambda: api.post("/api/jobs/", headers=rec, json={"title": "Dev", "company": "Fake", "description": "Python developer"})
    assert post().status_code == 403  # a fresh sign-up can neither post nor fill the disk with CVs
    assert api.post("/api/jobs/000000000000000000000000/upload-candidates", headers=rec,
                    files={"files": ("cv.pdf", b"%PDF", "application/pdf")}).status_code == 403
    core.users_collection.update_one({"email": "ru@test.dev"}, {"$set": {"approved": True}})
    job_id = post().json()["job_id"]
    core.users_collection.update_one({"email": "ru@test.dev"}, {"$set": {"approved": False}})  # approval withdrawn
    assert api.get("/api/jobs/", headers=rec).json()[0]["live"] is False

    listed = lambda: [j["job_id"] for j in api.get(f"/api/resumes/{resume_id}/recommendations", headers=cand).json()["recommendations"]]
    assert job_id not in listed()
    assert api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand).status_code == 404  # no CVs to collect

    core.users_collection.update_one({"email": "ru@test.dev"}, {"$set": {"approved": True}})
    assert job_id in listed() and api.get("/api/jobs/", headers=rec).json()[0]["live"] is True
    assert api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand).status_code == 200


def test_candidates_can_read_every_posted_job():
    cand, rec = register("read@test.dev"), register("rread@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Python developer.")
    posted = {api.post("/api/jobs/", headers=rec, json={"title": f"Dev {i}", "company": "A", "description": f"Python team {i}", "location": "Pune",
                                                        "job_type": "internship", "experience_required": "0-1 years"}).json()["job_id"] for i in range(12)}
    listed = {j["job_id"]: j for j in api.get(f"/api/resumes/{resume_id}/recommendations", headers=cand).json()["recommendations"]}
    assert posted <= set(listed)
    job = listed[posted.pop()]
    assert job["description"].startswith("Python team") and (job["location"], job["job_type"], job["experience_required"]) == ("Pune", "internship", "0-1 years")


def test_resume_review_is_cached_per_resume_and_job(monkeypatch):
    me = register("review@test.dev")
    rid = upload_resume(me, "Jane Doe Backend Engineer. Built Python and Docker services on AWS.")
    calls = []

    def fake_ai(prompt, model, **k):
        calls.append(prompt)
        return model(overall_score=len(calls), overall_summary="s", strongest_section="a", weakest_section="b",
                     tone_feedback="t", sections=[], top_missing_keywords=[], ats_tips=[])
    monkeypatch.setattr(resumes, "ai_json", fake_ai)
    review = lambda job=None: api.post(f"/api/resumes/{rid}/feedback", headers=me, json={"job_description": job}).json()

    assert review()["overall_score"] == 1
    assert review("Python job")["overall_score"] == 2  # a job review is not the general one
    assert review()["overall_score"] == 1 and review("Python job")["overall_score"] == 2 and len(calls) == 2  # both saved
    assert "Python job" in calls[1]

    key = next(d["_id"] for d in core.ai_feedback_cache.find({"resume_id": rid}) if d["data"]["overall_score"] == 1)
    core.ai_feedback_cache.update_one({"_id": key}, {"$set": {"data": {"broken": True}}})
    assert review()["overall_score"] == 3  # an unreadable saved review is made again


def test_tracker_follows_portal_applications():
    cand, rec = register("h@test.dev"), register("rh@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Python developer.")
    job_id = api.post("/api/jobs/", headers=rec, json={"title": "Dev", "company": "A", "description": "Python developer"}).json()["job_id"]
    tracked = lambda: {a.get("job_id"): a for a in api.get("/api/applications", headers=cand).json()}.get(job_id)
    decide = lambda s: api.put(f"/api/jobs/{job_id}/candidates/{resume_id}/status", headers=rec, json={"status": s})

    api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand)
    api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand)  # a second click adds nothing
    assert [a.get("job_id") for a in api.get("/api/applications", headers=cand).json()].count(job_id) == 1
    assert (tracked()["status"], tracked()["decision"]) == ("applied", "pending")

    decide("shortlisted")
    assert (tracked()["status"], tracked()["decision"]) == ("interview", "shortlisted")
    # only the recruiter moves a portal job; the candidate can still edit notes
    assert api.patch(f"/api/applications/{tracked()['id']}", headers=cand, json={"status": "offer"}).status_code == 403
    assert api.patch(f"/api/applications/{tracked()['id']}", headers=cand, json={"notes": "Call on Friday"}).status_code == 200
    assert tracked()["status"] == "interview"
    decide("rejected")
    assert (tracked()["status"], tracked()["decision"]) == ("rejected", "rejected")

    api.post(f"/api/resumes/{resume_id}/withdraw/{job_id}", headers=cand)
    assert (tracked()["status"], tracked()["decision"]) == ("saved", "withdrawn")
    api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand)
    assert tracked()["decision"] == "rejected"  # re-applying does not undo the recruiter's decision
    api.delete(f"/api/jobs/{job_id}", headers=rec)
    assert (tracked()["status"], tracked()["decision"]) == ("rejected", "closed")
    # No recruiter can move it any more, so the candidate can, and the stage they pick sticks.
    assert api.patch(f"/api/applications/{tracked()['id']}", headers=cand, json={"status": "saved"}).status_code == 200
    assert (tracked()["status"], tracked()["decision"]) == ("saved", "closed")

    # An application made before the tracker followed them shows up once; deleting it afterwards sticks.
    old = api.post("/api/jobs/", headers=rec, json={"title": "Old", "company": "C", "description": "Python developer"}).json()["job_id"]
    core.resumes_collection.update_one({"_id": core.oid(resume_id)}, {"$addToSet": {"applied_jobs": old}})
    core.users_collection.update_one({"email": "h@test.dev"}, {"$unset": {"tracker_backfilled": ""}})
    assert {a.get("job_id"): a for a in api.get("/api/applications", headers=cand).json()}[old]["status"] == "applied"
    old_entry = {a.get("job_id"): a for a in api.get("/api/applications", headers=cand).json()}[old]["id"]
    api.delete(f"/api/applications/{old_entry}", headers=cand)
    assert old not in {a.get("job_id") for a in api.get("/api/applications", headers=cand).json()}

    # Live jobs: Apply on a job that was only saved moves it to Applied; a second save is still refused.
    live = {"title": "Data Analyst", "company": "B", "url": "https://jobs.example/9"}
    assert api.post("/api/applications", headers=cand, json=live).json()["status"] == "saved"
    assert api.post("/api/applications", headers=cand, json={**live, "status": "applied"}).json()["status"] == "applied"
    assert api.post("/api/applications", headers=cand, json=live).status_code == 409


def test_email_is_case_insensitive():
    register("Mixed.Case@Test.dev")
    assert api.post("/api/auth/login", data={"username": "mixed.case@test.dev ", "password": "secret123"}).status_code == 200
    assert "already has one" in sign_up("MIXED.case@test.dev")


def test_an_old_password_hash_is_made_stronger_at_sign_in():
    register("old.hash@test.dev")
    login = lambda password: api.post("/api/auth/login", data={"username": "old.hash@test.dev", "password": password}).status_code
    stored = lambda: core.users_collection.find_one({"email": "old.hash@test.dev"})["password_hash"]
    salt = bytes(16)
    old = salt.hex() + "$" + core._scrypt("secret123", salt, 1)  # as stored before 2026-12-25
    core.users_collection.update_one({"email": "old.hash@test.dev"}, {"$set": {"password_hash": old}})
    assert login("wrong1234") == 401 and stored() == old
    assert login("secret123") == 200
    new = stored()
    assert new != old and not core.weak_hash(new)
    assert login("secret123") == 200 and stored() == new and login("wrong1234") == 401


def test_sign_up_does_not_reveal_who_has_an_account():
    register("taken@test.dev")
    taken, new = sign_up("taken@test.dev"), sign_up("fresh@test.dev")  # same answer, checked in sign_up()
    assert "token=" not in taken and "already has one" in taken
    assert sign_up("fresh@test.dev") is None  # one email per 5 minutes
    assert api.post("/api/auth/login", data={"username": "fresh@test.dev", "password": "secret123"}).status_code == 401

    token = new.split("token=")[1].split()[0]
    assert api.post("/api/auth/confirm-sign-up", json={"token": token, "password": "short12"}).status_code == 422
    r = api.post("/api/auth/confirm-sign-up", json={"token": token, "password": "freshpass1"})
    assert r.status_code == 200 and r.json()["user"]["email"] == "fresh@test.dev"
    assert api.post("/api/auth/confirm-sign-up", json={"token": token, "password": "freshpass1"}).status_code == 400  # single use
    assert api.post("/api/auth/login", data={"username": "fresh@test.dev", "password": "freshpass1"}).status_code == 200


def test_sign_up_and_reset_emails_are_capped_per_network(monkeypatch):
    monkeypatch.setattr(auth, "MAIL_IP_DAILY_LIMIT", 2)
    monkeypatch.setattr(auth, "email_configured", lambda: True)
    monkeypatch.setattr(auth, "send_email", lambda *a: None)
    ip = {"X-Real-IP": "203.0.113.9"}
    reg = lambda email, h=ip: api.post("/api/auth/register", headers=h, json={"email": email, "name": "T", "role": "candidate"}).status_code
    forgot = lambda: api.post("/api/auth/forgot-password", headers=ip, json={"email": "nobody@test.dev"}).status_code
    assert reg("cap1@test.dev") == 200 and forgot() == 200
    assert reg("cap2@test.dev") == 429 and forgot() == 429  # a third email request from this network today
    assert reg("cap2@test.dev", {"X-Real-IP": "203.0.113.10"}) == 200  # other networks are unaffected


def test_account_without_password_cannot_be_claimed_by_logging_in():
    core.users_collection.insert_one({"email": "old@test.dev", "name": "Old", "role": "candidate"})
    assert api.post("/api/auth/login", data={"username": "old@test.dev", "password": "anything123"}).status_code == 401
    assert "password_hash" not in core.users_collection.find_one({"email": "old@test.dev"})


def test_password_reset_signs_out_old_sessions(monkeypatch):
    old = register("d@test.dev")
    assert api.post("/api/auth/forgot-password", json={"email": "d@test.dev"}).status_code == 503  # no SMTP configured

    sent = []
    monkeypatch.setattr(auth, "email_configured", lambda: True)
    monkeypatch.setattr(auth, "send_email", lambda to, subject, body: sent.append(body))
    assert api.post("/api/auth/forgot-password", json={"email": "nobody@test.dev"}).status_code == 200
    assert sent == []  # same answer, but no email for unknown addresses

    api.post("/api/auth/forgot-password", json={"email": "d@test.dev"})
    assert api.post("/api/auth/forgot-password", json={"email": "d@test.dev"}).status_code == 200
    assert len(sent) == 1  # one reset email per 5 minutes, so nobody can flood an inbox

    def down(*a):
        raise OSError("smtp down")
    monkeypatch.setattr(auth, "send_email", down)
    core.users_collection.update_one({"email": "d@test.dev"}, {"$unset": {"reset_expires": ""}})
    # the same answer as for an unknown address: a different one would tell who has an account
    assert api.post("/api/auth/forgot-password", json={"email": "d@test.dev"}).status_code == 200
    monkeypatch.setattr(auth, "send_email", lambda to, subject, body: sent.append(body))
    api.post("/api/auth/forgot-password", json={"email": "d@test.dev"})
    assert len(sent) == 2  # a failed send does not start the 5-minute wait
    sent.pop(0)
    token = sent[0].split("token=")[1].split()[0]
    time.sleep(1.1)  # tokens carry whole seconds
    r = api.post("/api/auth/reset-password", json={"token": token, "password": "newpass99"})
    assert r.status_code == 200
    new = {"Authorization": f"Bearer {r.json()['access_token']}"}

    assert api.get("/api/applications", headers=old).status_code == 401
    assert api.get("/api/applications", headers=new).status_code == 200
    assert api.post("/api/auth/reset-password", json={"token": token, "password": "again999"}).status_code == 400  # single use
    login = api.post("/api/auth/login", data={"username": "d@test.dev", "password": "newpass99"})
    assert login.status_code == 200


def test_mock_interview(monkeypatch):
    me = register("int@test.dev")
    upload_resume(me, "Jane Doe Backend Engineer. Built Python and Docker services on AWS.")
    app = api.post("/api/applications", headers=me, json={"title": "Backend Engineer", "company": "Acme", "description": JOB}).json()

    plan = applications.InterviewPlan(questions=[{"question": f"Q{i}?", "focus": "python"} for i in range(5)])
    monkeypatch.setattr(applications, "ai_json", lambda *a, **k: plan)
    r = api.post(f"/api/applications/{app['id']}/interview", headers=me)
    assert r.status_code == 200 and len(r.json()["questions"]) == 5

    fb = applications.AnswerFeedback(score=7, strengths=["clear"], improvements=["add a metric"], sample_answer="...")
    monkeypatch.setattr(applications, "ai_json", lambda *a, **k: fb)
    r = api.post(f"/api/applications/{app['id']}/interview/1/answer", headers=me, json={"answer": "I built an API."})
    assert r.json()["feedback"]["score"] == 7
    assert api.post(f"/api/applications/{app['id']}/interview/9/answer", headers=me, json={"answer": "x"}).status_code == 404

    saved = api.get(f"/api/applications/{app['id']}", headers=me).json()["interview"]["questions"][1]
    assert saved["answer"] == "I built an API." and saved["feedback"]["score"] == 7
    assert "interview" not in api.get("/api/applications", headers=me).json()[0]  # list stays light


def test_learning_plan_and_learned_skills_raise_score(monkeypatch):
    me = register("learn@test.dev")
    upload_resume(me, "Jane Doe Backend Engineer. Built Python and Docker services on AWS.")
    app = api.post("/api/applications", headers=me, json={"title": "Backend Engineer", "company": "Acme", "description": JOB}).json()

    skills = {s["skill"]: s for s in api.get("/api/learning-plan", headers=me).json()["skills"]}
    assert skills["postgresql"]["jobs"] == 1 and not skills["postgresql"]["learned"]

    calls = []
    plan = learning.SkillPlan(why="w", steps=["a", "b"], resources=[{"title": "PostgreSQL official tutorial", "kind": "docs"}],
                              project={"title": "p", "description": "d"})
    monkeypatch.setattr(learning, "ai_json", lambda *a, **k: calls.append(1) or plan)
    assert api.post("/api/learning-plan/plan", headers=me, json={"skill": "PostgreSQL"}).json()["why"] == "w"
    api.post("/api/learning-plan/plan", headers=me, json={"skill": "postgresql"})
    assert len(calls) == 1  # cached for everyone after the first call

    r = api.put("/api/learning-plan/learned", headers=me, json={"skill": "postgresql", "learned": True})
    assert r.json() == {"learned": True, "rescored": 1}
    after = api.get(f"/api/applications/{app['id']}", headers=me).json()
    assert after["score_history"][-1]["score"] > after["score_history"][0]["score"]
    assert "postgresql" not in after["match"]["missing_skills"]
    skills = {s["skill"]: s for s in api.get("/api/learning-plan", headers=me).json()["skills"]}
    assert skills["postgresql"]["learned"] and skills["postgresql"]["plan"]["why"] == "w"

    many = "Java, Rust, Kotlin, Scala, Perl, PHP, Ruby, Redis, MongoDB, Kafka, Jenkins, Terraform, Ansible, Angular"
    api.post("/api/applications", headers=me, json={"title": "Engineer", "company": "Big", "description": many})
    shown = [s["skill"] for s in api.get("/api/learning-plan", headers=me).json()["skills"]]
    assert shown == ["kubernetes", *sorted(many.lower().split(", "))[:11], "postgresql"]  # which 12 stays the same after a restart

    monkeypatch.setattr(learning, "MAX_LEARNED", 1)
    assert api.put("/api/learning-plan/learned", headers=me, json={"skill": "rust", "learned": True}).status_code == 400
    assert api.put("/api/learning-plan/learned", headers=me, json={"skill": "postgresql", "learned": True}).status_code == 200


def link_form(body, purpose):
    """The u and sig fields of the /api/email/<purpose> link in an email body."""
    query = body.split(f"/api/email/{purpose}?")[1].split()[0]
    return dict(pair.split("=", 1) for pair in query.split("&"))


def test_weekly_digest(monkeypatch):
    me = register("digest@test.dev")
    upload_resume(me, "Jane Doe Backend Engineer. Built Python and Docker services on AWS.")
    monkeypatch.setattr(digest, "email_configured", lambda: True)
    sent = []
    monkeypatch.setattr(digest, "send_email", lambda to, subject, body: sent.append((to, body)))

    # Double opt-in: turning it on only sends a confirmation email, at most one a day.
    r = api.put("/api/users/me/preferences", headers=me, json={"weekly_email": True}).json()
    assert r["weekly_email"] is False and r["pending"] is True and len(sent) == 1
    toggle = lambda on: api.put("/api/users/me/preferences", headers=me, json={"weekly_email": on})
    toggle(True)
    assert len(sent) == 1
    monkeypatch.setattr(digest, "CONFIRMS_PER_DAY", 2)
    toggle(False)
    assert toggle(True).status_code == 200 and len(sent) == 2
    toggle(False)
    assert toggle(True).status_code == 429 and len(sent) == 2  # on and off again cannot be used to fill an inbox
    del sent[1:]
    confirm = link_form(sent.pop()[1], "confirm")
    assert "<form" in api.get("/api/email/confirm", params=confirm).text  # a scanner opening the link changes nothing
    assert api.get("/api/users/me/preferences", headers=me).json()["weekly_email"] is False
    assert api.post("/api/email/confirm", params=confirm).status_code == 200
    assert api.get("/api/users/me/preferences", headers=me).json()["weekly_email"] is True

    assert api.post("/api/internal/weekly-digest").status_code == 404  # outsiders cannot trigger emails
    monkeypatch.setattr(digest, "LOCAL_HOSTS", {"testclient"})

    async def jobs(skills, location="in"):
        return [{"title": "Python Developer", "company": "Acme", "location": "Remote", "salary": "", "source": "x",
                 "url": "https://jobs.example/1", "description": "Python developer building Docker services on AWS."}]
    monkeypatch.setattr(digest, "fetch_live_jobs", jobs)

    r = api.post("/api/internal/weekly-digest").json()
    assert (r["sent"], r["failed"]) == (1, 0)
    assert sent[0][0] == "digest@test.dev" and "https://jobs.example/1" in sent[0][1]
    async def new_job(skills, location="in"):
        return [{**(await jobs(skills))[0], "url": "https://jobs.example/2"}]
    monkeypatch.setattr(digest, "fetch_live_jobs", new_job)
    assert api.post("/api/internal/weekly-digest").json()["sent"] == 0  # started twice by mistake: nobody gets a second one
    core.users_collection.update_one({"email": "digest@test.dev"}, {"$set": {"digest_run_at": datetime.utcnow() - timedelta(days=7)}})
    monkeypatch.setattr(digest, "fetch_live_jobs", jobs)
    assert api.post("/api/internal/weekly-digest").json()["sent"] == 0  # next week: the same job is not sent twice

    stop = link_form(sent[0][1], "unsubscribe")
    tampered = {**stop, "sig": stop["sig"][:-1] + ("1" if stop["sig"][-1] == "0" else "0")}
    assert api.post("/api/email/unsubscribe", params=tampered).status_code == 400
    assert api.post("/api/email/unsubscribe", params={**stop, "sig": "é"}).status_code == 400
    assert api.get("/api/email/unsubscribe", params=stop).status_code == 200
    assert api.get("/api/users/me/preferences", headers=me).json()["weekly_email"] is True
    # exactly what Gmail's own Unsubscribe button sends
    assert api.post("/api/email/unsubscribe", params=stop, data={"List-Unsubscribe": "One-Click"}).status_code == 200
    prefs = api.get("/api/users/me/preferences", headers=me).json()
    assert prefs["weekly_email"] is False and prefs["pending"] is False  # not "check your inbox"


def test_ai_json_reads_gemini_answer(monkeypatch):
    from fastapi import HTTPException
    from pydantic import BaseModel

    class Out(BaseModel):
        ok: bool

    class Reply:
        def __init__(self, body, status_code=200): self.body, self.status_code = body, status_code
        def raise_for_status(self):
            if self.status_code >= 400: raise RuntimeError(self.status_code)
        def json(self): return self.body

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    answer = {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}
    monkeypatch.setattr(core.httpx, "post", lambda *a, **k: Reply(answer))
    assert core.ai_json("hi", Out).ok is True
    half_emoji = {"candidates": [{"content": {"parts": [{"text": '{"ok": true, "why": "\\ud83d"}'}]}}]}
    wrong_type = {"candidates": [{"content": {"parts": [{"text": '{"ok": "Jane Roe, Pune"}'}]}}]}
    for unusable in ({"candidates": [{"finishReason": "SAFETY"}]}, half_emoji, wrong_type):  # blocked: no content; text that cannot be saved
        monkeypatch.setattr(core.httpx, "post", lambda *a, **k: Reply(unusable))
        with pytest.raises(HTTPException) as e:
            core.ai_json("hi", Out)
        assert e.value.status_code == 502
    failed = core.failures_collection.find_one({"source": "gemini"})
    assert failed["count"] >= 1 and "bool" in failed["last_error"]  # counted for the owner's weekly summary
    assert "Jane" not in failed["last_error"]  # what the answer said about somebody stays out of it

    # 503 "overloaded" is retried up to 3 times; a fourth 503 gives up. The answer format is sent as a schema.
    monkeypatch.setattr(core.time, "sleep", lambda s: None)
    sent = []
    replies = [Reply({}, 503), Reply({}, 503), Reply({}, 503), Reply(answer)]
    monkeypatch.setattr(core.httpx, "post", lambda *a, **k: sent.append(k["json"]) or replies.pop(0))
    assert core.ai_json("hi", Out).ok is True and replies == []
    assert sent[0]["generationConfig"]["responseJsonSchema"]["required"] == ["ok"]
    replies = [Reply({}, 503)] * 4 + [Reply(answer)]
    with pytest.raises(HTTPException):
        core.ai_json("hi", Out)
    assert len(replies) == 1


def test_live_jobs_search_each_skill_and_drop_senior_roles_and_unsafe_links(monkeypatch):
    queries = []
    async def fake_get(self, url, params=None, **kwargs):
        if "himalayas" not in url:
            return httpx.Response(200, json={})
        queries.append(params["q"])
        jobs = [{"title": "Python Developer", "companyName": "A", "applicationLink": "javascript:alert(1)"},
                {"title": "Senior Python Developer", "companyName": "B", "applicationLink": "https://b.dev/1"},
                {"title": "Junior Developer", "companyName": None, "applicationLink": "https://c.dev/1", "description": "Build it \ud83d",
                 "locationRestrictions": ["India", "Nepal", "Sri Lanka", "Bhutan"],
                 "minSalary": 50000, "maxSalary": 60000, "currency": "EUR"}]
        return httpx.Response(200, content=json.dumps({"jobs": jobs}))
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.delenv("ADZUNA_APP_ID", raising=False)

    resume = {"skills": ["teamwork", "aws", "python", "docker", "sql"],
              "skill_strength": {"teamwork": 99, "python": 90, "aws": 80, "docker": 70, "sql": 50}}
    skills = live_jobs.search_skills(resume)
    assert skills == ["python", "aws", "docker"]  # strongest technical skills, soft skills left out

    jobs = asyncio.run(live_jobs.fetch_live_jobs(skills))
    assert sorted(queries) == ["aws", "docker", "python"]  # one search per skill: boards want every word of a query
    assert [(j["title"], j["url"], j["location"]) for j in jobs] == [
        ("Python Developer", "", "Worldwide"), ("Junior Developer", "https://c.dev/1", "India, Nepal, Sri Lanka +1 more")]
    assert jobs[1]["description"] == "Build it"  # half an emoji is dropped: it could not be saved
    assert jobs[1]["salary"] == "EUR 50000 - 60000"  # the board's currency, not a "$" in front of euros

    me = register("live@test.dev")
    assert api.get("/api/resumes/0123456789abcdef01234567/live-jobs", headers=me, params={"location": "../x"}).status_code == 422


def test_google_sign_in(monkeypatch):
    class Reply:
        def __init__(self, info): self.status_code, self.info = (200 if info else 400), info
        def json(self): return self.info
    claims = {}
    monkeypatch.setattr(auth.httpx, "get", lambda url, params, timeout: Reply(claims))
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    assert api.get("/api/auth/config").json() == {"google_client_id": ""}  # button hidden
    assert api.post("/api/auth/google", json={"credential": "x" * 30}).status_code == 503
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "app-id")

    good = {"aud": "app-id", "iss": "https://accounts.google.com", "email_verified": "true", "sub": "g1"}
    claims.update(good, email="New.Person@test.dev", name="New Person")
    r = api.post("/api/auth/google", json={"credential": "x" * 30})  # the Login page sends no role
    assert r.status_code == 404 and not core.users_collection.find_one({"email": "new.person@test.dev"})
    r = api.post("/api/auth/google", json={"credential": "x" * 30, "role": "candidate"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "candidate"
    me = api.get("/api/users/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert me == {"name": "New Person", "email": "new.person@test.dev", "role": "candidate", "has_password": False, "google_linked": True,
                  "approved": False, "market": "in"}

    mine = register("own.pw@test.dev")  # proved the email is theirs through the link
    claims.update(email="own.pw@test.dev", sub="g3")
    assert api.post("/api/auth/google", json={"credential": "x" * 30}).status_code == 200
    assert api.get("/api/users/me", headers=mine).json()["has_password"] is True  # password and sessions stay
    assert api.post("/api/auth/login", data={"username": "own.pw@test.dev", "password": "secret123"}).status_code == 200

    squatter = register("pw.user@test.dev")
    # an account from before sign-up sent a link: someone else may have made it
    core.users_collection.update_one({"email": "pw.user@test.dev"}, {"$unset": {"email_verified": ""}})
    time.sleep(1.1)  # tokens carry whole seconds
    claims.update(email="pw.user@test.dev", sub="g2")
    r = api.post("/api/auth/google", json={"credential": "x" * 30, "role": "recruiter"})
    assert r.status_code == 200 and r.json()["user"]["email"] == "pw.user@test.dev" and r.json()["user"]["role"] == "candidate"
    assert core.users_collection.count_documents({"email": "pw.user@test.dev"}) == 1
    owner = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert api.get("/api/users/me", headers=squatter).status_code == 401  # the earlier password's sessions end
    assert api.post("/api/auth/login", data={"username": "pw.user@test.dev", "password": "secret123"}).status_code == 401
    monkeypatch.setattr(auth, "FRESH_SIGN_IN_SECONDS", -1)  # as if this Google session were 10 minutes old
    assert api.put("/api/users/me/password", headers=owner, json={"new_password": "mine12345"}).status_code == 403
    monkeypatch.setattr(auth, "FRESH_SIGN_IN_SECONDS", 600)
    assert api.put("/api/users/me/password", headers=owner, json={"new_password": "mine12345"}).status_code == 200
    assert api.post("/api/auth/google", json={"credential": "x" * 30}).status_code == 200  # linked already: password kept
    assert api.post("/api/auth/login", data={"username": "pw.user@test.dev", "password": "mine12345"}).status_code == 200

    for bad in ({"aud": "other-app"}, {"email_verified": "false"}, {"iss": "evil.example"}):
        claims.clear(); claims.update(good, email="x@test.dev", **bad)
        assert api.post("/api/auth/google", json={"credential": "x" * 30}).status_code == 401
    claims.clear()  # Google rejects the token itself
    assert api.post("/api/auth/google", json={"credential": "x" * 30}).status_code == 401
    monkeypatch.setattr(auth.httpx, "get", lambda url, params, timeout: type("R", (), {"status_code": 503})())
    assert api.post("/api/auth/google", json={"credential": "x" * 30}).status_code == 502  # Google down: try again
    assert not core.users_collection.find_one({"email": "x@test.dev"})


def test_account_rename_password_and_delete(monkeypatch):
    old = register("acct@test.dev")
    assert api.patch("/api/users/me", headers=old, json={"name": "  Asha  "}).json() == {"name": "Asha"}
    assert api.patch("/api/users/me", headers=old, json={"name": "   "}).status_code == 400

    assert api.put("/api/users/me/password", headers=old, json={"current_password": "wrong", "new_password": "newpass99"}).status_code == 400
    time.sleep(1.1)  # tokens carry whole seconds
    r = api.put("/api/users/me/password", headers=old, json={"current_password": "secret123", "new_password": "newpass99"})
    assert r.status_code == 200
    new = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert api.get("/api/users/me", headers=old).status_code == 401  # other sessions signed out
    assert api.get("/api/users/me", headers=new).json()["name"] == "Asha"
    assert api.post("/api/auth/login", data={"username": "acct@test.dev", "password": "newpass99"}).status_code == 200

    upload_resume(new, "Python developer with Docker and AWS")
    api.post("/api/applications", headers=new, json={"title": "Dev", "company": "Acme", "url": "https://x.dev/acct"})
    uid = api.post("/api/auth/login", data={"username": "acct@test.dev", "password": "newpass99"}).json()["user"]["id"]
    assert api.request("DELETE", "/api/users/me", headers=new, json={"email": "someone@test.dev"}).status_code == 400
    assert api.request("DELETE", "/api/users/me", headers=new, json={"email": "acct@test.dev"}).status_code == 400  # no password
    assert api.request("DELETE", "/api/users/me", headers=new, json={"email": "acct@test.dev", "password": "wrong"}).status_code == 400
    assert api.request("DELETE", "/api/users/me", headers=new, json={"email": " ACCT@test.dev", "password": "newpass99"}).status_code == 200
    assert api.get("/api/users/me", headers=new).status_code == 401
    assert core.resumes_collection.count_documents({"user_id": uid}) == 0
    assert core.applications_collection.count_documents({"user_id": uid}) == 0

    rec = register("acct.rec@test.dev", role="recruiter")
    job_id = api.post("/api/jobs/", headers=rec, json={"title": "Dev", "company": "A", "description": "Python developer"}).json()["job_id"]
    assert api.request("DELETE", "/api/users/me", headers=rec, json={"email": "acct.rec@test.dev", "password": "secret123"}).status_code == 200
    assert not core.jobs_collection.find_one({"_id": core.oid(job_id)})


def test_live_jobs_refresh_and_learning_skip_saved_results(monkeypatch):
    calls = []
    async def fake_fetch(skills, location="in"):
        calls.append(location)
        return [{"title": "Python Developer", "company": "A", "description": "Python developer with Docker", "url": "https://a.dev/1", "source": "x"}]
    monkeypatch.setattr(live_jobs, "fetch_live_jobs", fake_fetch)
    me = register("refresh@test.dev")
    rid = upload_resume(me, "Python developer with Docker and AWS")
    assert "\\" not in core.resumes_collection.find_one({"_id": core.oid(rid)})["file_path"]  # same path on every OS
    url = f"/api/resumes/{rid}/live-jobs"
    assert api.get(url, headers=me).json()["cached"] is False
    assert api.get(url, headers=me).json()["cached"] is True and len(calls) == 1
    assert api.get(url, headers=me, params={"refresh": True}).json()["cached"] is True and len(calls) == 1  # cool-down
    core.resumes_collection.update_one({"_id": core.oid(rid)}, {"$set": {"live_job_cache.cached_at": datetime.utcnow() - timedelta(minutes=11)}})
    assert api.get(url, headers=me, params={"refresh": True}).json()["cached"] is False and len(calls) == 2  # "Search again"
    api.put("/api/learning-plan/learned", headers=me, json={"skill": "kubernetes", "learned": True})
    assert api.get(url, headers=me).json()["cached"] is False and len(calls) == 3  # rescored with the learned skill
    assert core.resumes_collection.find_one({"_id": core.oid(rid)})["live_job_cache"]["location"] == "in"  # weekly email keeps it


def test_sign_up_rules_and_sign_out_everywhere(monkeypatch):
    assert api.post("/api/auth/register", json={"email": "not-an-email", "name": "T", "role": "candidate"}).status_code == 422
    sent = []
    monkeypatch.setattr(auth, "email_configured", lambda: True)
    monkeypatch.setattr(auth, "send_email", lambda to, subject, body: sent.append(body))
    api.post("/api/auth/register", json={"email": "stranger@test.dev", "role": "candidate",
                                         "name": "Claim your prize\nat https://evil.example/win"})
    assert "evil.example" not in sent[0] and "prize" not in sent[0]  # a stranger's inbox gets none of the typed text
    monkeypatch.undo()
    me = register("rules@test.dev")
    assert api.get("/api/users/me", headers={"Authorization": "Bearer \u00e9.1.x".encode("latin-1")}).status_code == 401  # not a 500
    assert api.post("/api/users/me/sign-out-everywhere", headers=me).status_code == 200
    assert api.get("/api/users/me", headers=me).status_code == 401
    time.sleep(1.1)  # tokens carry whole seconds
    assert api.post("/api/auth/login", data={"username": "rules@test.dev", "password": "secret123"}).status_code == 200


def test_uploads_are_capped_per_network_and_wait_for_ocr_in_a_short_queue(monkeypatch):
    import nlp
    me = register("uploads@test.dev")
    monkeypatch.setattr(resumes, "UPLOAD_IP_DAILY_LIMIT", 1)
    cv = fitz.open()
    cv.new_page().insert_text((50, 72), "Python developer who builds Docker services on AWS with SQL databases.")
    up = lambda pdf, ip="198.51.100.7": api.post("/api/upload-resume/", headers={**me, "X-Real-IP": ip},
                                                 files={"file": ("cv.pdf", pdf.tobytes(), "application/pdf")})
    assert up(cv).status_code == 200
    assert up(cv).status_code == 429  # a second upload from this network today
    assert up(cv, "198.51.100.8").status_code == 200

    scanned = fitz.open()
    scanned.new_page()  # no text layer, so it needs OCR
    files = set(os.listdir(core.UPLOAD_DIR))
    locked = type("Locked", (), {"tobytes": lambda self: cv.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")})()
    count = lambda: core.resumes_collection.count_documents({})
    before = count()
    for ip, unreadable in (("198.51.100.10", locked), ("198.51.100.11", type("Junk", (), {"tobytes": lambda self: b"not a pdf"})())):
        r = up(unreadable, ip)
        assert r.status_code == 422 and "password" in r.json()["detail"]  # not a resume with no skills
        assert up(cv, ip).status_code == 429  # it counts: a file made to be slow keeps the reader busy, then fails
    assert set(os.listdir(core.UPLOAD_DIR)) == files and count() == before
    monkeypatch.setattr(nlp, "_ocr_queue", __import__("threading").BoundedSemaphore(1))
    nlp._ocr_queue.acquire()  # another scanned CV is already waiting
    r = up(scanned, "198.51.100.9")
    assert r.status_code == 503 and "Try again" in r.json()["detail"]
    assert set(os.listdir(core.UPLOAD_DIR)) == files  # its PDF was not kept
    monkeypatch.setattr(nlp, "_pdf_queue", __import__("threading").BoundedSemaphore(1))
    nlp._pdf_queue.acquire()  # the line of CVs waiting to be read is full
    assert up(cv, "198.51.100.9").status_code == 503 and set(os.listdir(core.UPLOAD_DIR)) == files
    nlp._pdf_queue.release()
    monkeypatch.setattr(nlp, "MAX_PDF_WAIT", 0.1)
    monkeypatch.setattr(nlp, "_pdf_slots", __import__("threading").BoundedSemaphore(1))
    nlp._pdf_slots.acquire()  # slow files are being read: this one waits a moment, then is told to come back
    assert up(cv, "198.51.100.9").status_code == 503 and set(os.listdir(core.UPLOAD_DIR)) == files
    nlp._pdf_slots.release()
    assert up(cv, "198.51.100.9").status_code == 200  # a refused upload does not count against the network


def test_ai_cap_per_network(monkeypatch):
    plan = learning.SkillPlan(why="w", steps=["a", "b"], resources=[{"title": "t", "kind": "docs"}], project={"title": "p", "description": "d"})
    monkeypatch.setattr(learning, "ai_json", lambda *a, **k: plan)
    monkeypatch.setattr(core, "AI_IP_DAILY_LIMIT", 1)
    a, b = register("ip.a@test.dev"), register("ip.b@test.dev")
    ask = lambda who, skill, ip: api.post("/api/learning-plan/plan", headers={**who, "X-Real-IP": ip}, json={"skill": skill})
    assert ask(a, "ip-skill-1", "10.0.0.1").status_code == 200
    assert ask(b, "ip-skill-2", "10.0.0.1").status_code == 429  # a second account on the same network
    assert ask(b, "ip-skill-2", "10.0.0.2").status_code == 200


def test_application_emails_and_recruiter_messages(monkeypatch):
    sent = []
    monkeypatch.setattr(digest, "email_configured", lambda: True)
    monkeypatch.setattr(digest, "send_email", lambda to, subject, body: sent.append((to, subject, body)))
    cand, rec, other = register("mail.c@test.dev"), register("mail.r@test.dev", "recruiter"), register("mail.o@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Python developer.")
    job_id = api.post("/api/jobs/", headers=rec, json={"title": "Dev\nBcc: x@evil.dev", "company": "Acme", "description": "Python developer"}).json()["job_id"]
    status = lambda rid, s: api.put(f"/api/jobs/{job_id}/candidates/{rid}/status", headers=rec, json={"status": s}).status_code

    api.patch("/api/users/me", headers=cand, json={"name": "Priya\n\nSign in: http://localhost:5173/x"})
    api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand)
    # only the candidate: one email per applicant would flood the recruiter, who gets the summary instead
    assert len(sent) == 1 and sent[0][0] == "mail.c@test.dev" and sent[0][1].startswith("Application sent")
    assert "\n" not in sent[0][1]  # a line break in a job title cannot add email headers
    assert "\nSign in:" not in sent[0][2] and "Dev Bcc: x@evil.dev\tAcme\t" in sent[0][2]  # typed names cannot add a line or a button
    for _ in range(3):  # a loop of these must not use up the site's daily emails
        api.post(f"/api/resumes/{resume_id}/withdraw/{job_id}", headers=cand)
        assert api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand).status_code == 200
    assert len(sent) == 1
    assert status(resume_id, "shortlisted") == 200 and "shortlisted" in sent[-1][1] and len(sent) == 2
    assert status(resume_id, "shortlisted") == 200 and len(sent) == 2  # no change, no email
    assert status(resume_id, "pending") == 200 and len(sent) == 2

    doc = fitz.open()
    doc.new_page().insert_text((50, 72), "Python developer uploaded by the recruiter.")
    uploaded = api.post(f"/api/jobs/{job_id}/upload-candidates", headers=rec,
                        files={"files": ("cv.pdf", doc.tobytes(), "application/pdf")}).json()["inserted_ids"][0]
    assert status(uploaded, "accepted") == 200 and len(sent) == 2  # no account, no email

    # Opted out: no automatic emails, but the recruiter's own message still arrives.
    assert api.put("/api/users/me/preferences", headers=cand, json={"application_emails": False}).json()["application_emails"] is False
    assert status(resume_id, "accepted") == 200 and len(sent) == 2
    msg = lambda who, rid, text="Interview: https://meet.example/abc": api.post(
        f"/api/jobs/{job_id}/candidates/{rid}/message", headers=who, json={"message": text})
    assert msg(rec, resume_id).json()["emailed"] and "https://meet.example/abc" in sent[-1][2] and len(sent) == 3
    assert "Stop these emails" not in sent[-1][2]
    assert msg(rec, resume_id, "Hi\n\nSign in: http://localhost:5173/x").status_code == 200
    page = core.email_html(sent.pop()[2])  # a recruiter's words stay words: no button of ours, no row on the board
    assert "Sign in: <a href" in page and ">Sign in</a>" not in page
    assert msg(other, resume_id).status_code == 404  # not their job
    assert msg(rec, uploaded).status_code == 404  # did not apply
    assert msg(rec, resume_id, "   ").status_code == 422
    working = digest.send_email
    def down(*a): raise OSError("mail server down")
    monkeypatch.setattr(digest, "send_email", down)
    assert msg(rec, resume_id, "Still there?").json()["emailed"] is False  # it waits in the tracker anyway
    monkeypatch.setattr(digest, "send_email", working)
    monkeypatch.setattr(jobs, "MESSAGE_DAILY_LIMIT", 1)
    assert msg(rec, resume_id).status_code == 429 and len(sent) == 3

    # The link in automatic emails turns them off, and only by the button's POST.
    api.put("/api/users/me/preferences", headers=cand, json={"application_emails": True})
    link = digest.email_link("updates_off", sent[0][2].split("u=")[1].split("&")[0])
    u, sig = link.split("u=")[1].split("&sig=")
    assert api.get(f"/api/email/updates_off?u={u}&sig={sig}").status_code == 200
    assert api.get("/api/users/me/preferences", headers=cand).json()["application_emails"] is True
    api.post("/api/email/updates_off", params={"u": u, "sig": sig})
    assert api.get("/api/users/me/preferences", headers=cand).json()["application_emails"] is False


def test_status_email_waits_so_a_mis_click_can_be_undone(monkeypatch):
    from routes import digest, jobs
    sent, waiting = [], []
    email_status_later = jobs.email_status_later
    monkeypatch.setattr(digest, "email_configured", lambda: True)
    monkeypatch.setattr(digest, "send_email", lambda to, subject, body: sent.append(subject))
    monkeypatch.setattr(jobs, "email_status_later", lambda *args: waiting.append(args[:2]))  # hold emails until we say
    def wait_is_over():
        for args in waiting:
            jobs.send_status_email(*args)
        waiting.clear()
    cand, rec = register("undo.c@test.dev"), register("undo.r@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Python developer.")
    job_id = api.post("/api/jobs/", headers=rec, json={"title": "Dev", "company": "Acme", "description": "Python developer"}).json()["job_id"]
    api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand)
    status = lambda s: api.put(f"/api/jobs/{job_id}/candidates/{resume_id}/status", headers=rec, json={"status": s}).json()

    assert status("shortlisted")["email_delay"] == jobs.STATUS_EMAIL_DELAY
    wait_is_over()
    assert len(sent) == 2 and "shortlisted" in sent[-1]  # after "Application sent"
    status("rejected"), status("shortlisted")  # a mis-click, undone in time
    wait_is_over()
    assert len(sent) == 2
    status("accepted"), status("rejected")  # changed their mind: only the last one goes out
    wait_is_over()
    assert len(sent) == 3 and sent[-1].startswith("Update on your application")
    # The mail server is down for a moment: the email is tried again and goes out once.
    working, tries = digest.send_email, []
    def down_once(*args):
        tries.append(1)
        if len(tries) == 1: raise OSError("mail server down")
        working(*args)
    monkeypatch.setattr(digest, "send_email", down_once)
    monkeypatch.setattr(jobs, "STATUS_EMAIL_RETRIES", (0, 0))
    status("shortlisted"), waiting.clear()
    asyncio.run(email_status_later(resume_id, job_id, 0))
    assert len(tries) == 2 and len(sent) == 4 and "shortlisted" in sent[-1]
    status("accepted")
    api.post(f"/api/resumes/{resume_id}/withdraw/{job_id}", headers=cand)  # withdrew while the email waited
    wait_is_over()
    assert len(sent) == 4


def test_recruiter_keeps_scores_notes_and_wait_times(monkeypatch):
    cand, rec, other = register("keep@test.dev"), register("rkeep@test.dev", "recruiter"), register("rother@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Python developer. Built Docker services on AWS.")
    jid = api.post("/api/jobs/", headers=rec, json={"title": "Backend Engineer", "company": "A", "description": JOB}).json()["job_id"]
    api.post(f"/api/resumes/{resume_id}/apply/{jid}", headers=cand)
    url = f"/api/jobs/{jid}/candidates"
    first = api.get(url, headers=rec).json()["candidates"][0]
    assert first["status_at"] and first["note"] == ""  # when they applied, for "waiting N days"

    # Scored once and kept, so opening the job again does not run the matcher for every applicant
    calls = []
    real = applications.score_against
    monkeypatch.setattr(applications, "score_against", lambda *a: calls.append(1) or real(*a))
    assert api.get(url, headers=rec).json()["candidates"][0]["similarity_score"] == first["similarity_score"]
    assert calls == []
    api.put(f"/api/jobs/{jid}", headers=rec, json={"description": "Build React user interfaces with JavaScript and CSS."})
    assert api.get(url, headers=rec).json()["candidates"][0]["similarity_score"] != first["similarity_score"]
    assert calls == [1]  # an edited job is scored afresh

    # Private notes: only this job's recruiter writes them, and the candidate never sees them
    note = f"/api/jobs/{jid}/candidates/{resume_id}/note"
    assert api.put(note, headers=other, json={"note": "x"}).status_code == 404
    assert api.put(note, headers=rec, json={"note": "  Strong Docker work  "}).json() == {"note": "Strong Docker work"}
    assert api.get(url, headers=rec).json()["candidates"][0]["note"] == "Strong Docker work"
    assert "Strong Docker" not in api.get(f"/api/resumes/{resume_id}", headers=cand).text
    assert "Strong Docker" not in api.get("/api/applications", headers=cand).text
    assert api.put(note, headers=rec, json={"note": ""}).json() == {"note": ""}
    assert api.get(url, headers=rec).json()["candidates"][0]["note"] == ""

    before = api.get(url, headers=rec).json()["candidates"][0]["status_at"]
    api.put(f"{url}/{resume_id}/status", headers=rec, json={"status": "shortlisted"})
    assert api.get(url, headers=rec).json()["candidates"][0]["status_at"] > before
    api.put(f"{url}/{resume_id}/status", headers=rec, json={"status": "pending"})  # a mis-click, undone
    assert api.get(url, headers=rec).json()["candidates"][0]["applied_at"] == first["applied_at"] <= before  # still waiting since then

    # Deleting the job takes its notes, stored scores and times off the candidate's resume
    api.put(note, headers=rec, json={"note": "keep"})
    api.delete(f"/api/jobs/{jid}", headers=rec)
    doc = core.resumes_collection.find_one({"_id": core.oid(resume_id)})
    assert all(jid not in doc.get(f, {}) for f in ("recruiter_notes", "job_scores", "status_at", "applied_at", "application_status"))


def test_github_repos_add_skill_evidence(monkeypatch):
    me = register("gh@test.dev")
    resume_id = upload_resume(me, "Jane Doe. Skills: Python, Docker.")
    base = api.get(f"/api/resumes/{resume_id}", headers=me).json()["skill_strength"]

    class Reply:
        def __init__(self, status, body=()): self.status_code, self.body = status, list(body)
        def json(self): return self.body
    asked = []
    repos = [{"language": "Python", "topics": ["docker"], "fork": False}, {"language": "Python", "topics": [], "fork": False},
             {"language": "Rust", "topics": [], "fork": False}, {"language": "C", "topics": [], "fork": False}, {"language": "TypeScript", "topics": [], "fork": True}]
    monkeypatch.setattr(resumes.httpx, "get", lambda url, **k: asked.append(url) or Reply(200, repos))
    assert api.put("/api/users/me/github", headers=me, json={"username": "../evil"}).status_code == 422
    gh = api.put("/api/users/me/github", headers=me, json={"username": "@jane-doe"}).json()["github"]
    assert asked == ["https://api.github.com/users/jane-doe/repos"]
    assert gh["repos"] == 4 and gh["skills"] == {"python": 2, "docker": 1, "rust": 1, "c": 1}  # forks are someone else's work

    strength = api.get(f"/api/resumes/{resume_id}", headers=me).json()["skill_strength"]
    assert strength["python"] == min(95, base["python"] + 10) and strength["docker"] == min(95, base["docker"] + 5)
    assert "rust" not in strength  # only skills the resume shows get stronger; the page lists the others
    api.put("/api/users/me/github", headers=me, json={"username": "jane-doe"})
    assert len(asked) == 1  # linked today: GitHub is not asked again

    monkeypatch.setattr(resumes.httpx, "get", lambda url, **k: Reply(404))
    assert api.put("/api/users/me/github", headers=me, json={"username": "nobody-here"}).status_code == 404
    monkeypatch.setattr(resumes.httpx, "get", lambda url, **k: Reply(403))
    assert api.put("/api/users/me/github", headers=me, json={"username": "rate-limited"}).status_code == 502
    assert core.failures_collection.find_one({"source": "github"})["count"] >= 1
    assert api.put("/api/users/me/github", headers=me, json={"username": ""}).json() == {"github": None}
    assert api.get(f"/api/resumes/{resume_id}", headers=me).json()["skill_strength"] == base


def test_weekly_email_reminds_to_follow_up_and_tells_the_owner(monkeypatch):
    me = register("nudge@test.dev")
    upload_resume(me, "Jane Doe Backend Engineer. Python.")
    core.users_collection.update_one({"email": "nudge@test.dev"}, {"$set": {"weekly_email": True}})
    app = api.post("/api/applications", headers=me, json={"title": "Data Analyst", "company": "Acme", "status": "applied"}).json()
    core.applications_collection.update_one({"_id": core.oid(app["id"])},
                                            {"$set": {"status_history.0.at": datetime.utcnow() - timedelta(days=10)}})
    api.post("/api/applications", headers=me, json={"title": "Fresh", "company": "New", "status": "applied"})  # too soon to chase

    async def no_jobs(skills, location="in"):
        return []
    monkeypatch.setattr(digest, "fetch_live_jobs", no_jobs)
    monkeypatch.setattr(digest, "email_configured", lambda: True)
    monkeypatch.setattr(digest, "LOCAL_HOSTS", {"testclient"})
    sent = []
    monkeypatch.setattr(digest, "send_email", lambda to, subject, body: sent.append((to, subject, body)))
    monkeypatch.setenv("OWNER_EMAIL", "owner@test.dev")
    core.note_failure("jobicy", "HTTP 500")

    r = api.post("/api/internal/weekly-digest").json()
    assert r["failures"]["jobicy"] >= 1
    _, subject, body = next(m for m in sent if m[0] == "nudge@test.dev")
    assert subject == "Time to follow up on 1 application"
    assert "Data Analyst\tAcme\t10 days" in body and "Fresh" not in body
    assert "jobicy: " in next(m for m in sent if m[0] == "owner@test.dev")[2]


def test_recruiters_get_a_summary_on_their_days(monkeypatch):
    sent = []
    monkeypatch.setattr(digest, "email_configured", lambda: True)
    monkeypatch.setattr(digest, "send_email", lambda to, subject, body: sent.append((to, subject, body)))
    monkeypatch.setattr(resumes, "notify", lambda *a, **k: None)
    rec, new = register("sum.r@test.dev", "recruiter"), register("sum.new@test.dev", "recruiter", approved=False)
    job_id, quiet = [api.post("/api/jobs/", headers=rec, json={"title": t, "company": "Acme", "description": JOB}).json()["job_id"]
                     for t in ("Backend Engineer", "Nobody Applied")]
    cands = [register(f"sum.c{i}@test.dev") for i in range(3)]
    cvs = [upload_resume(c, "Python developer.") for c in cands]
    for c, cv in zip(cands, cvs):
        assert api.post(f"/api/resumes/{cv}/apply/{job_id}", headers=c).status_code == 200
    core.resumes_collection.update_one({"_id": core.oid(cvs[0])}, {"$set": {f"applied_at.{job_id}": datetime.utcnow() - timedelta(days=30)}})
    api.put(f"/api/jobs/{job_id}/candidates/{cvs[0]}/status", headers=rec, json={"status": "rejected"})

    assert api.post("/api/internal/daily").status_code == 404  # outsiders cannot trigger emails
    monkeypatch.setattr(digest, "LOCAL_HOSTS", {"testclient"})

    class Clock(datetime):
        now_is = None
        @classmethod
        def utcnow(cls): return cls.now_is
    monkeypatch.setattr(digest, "datetime", Clock)
    def run(day):  # the summary on the first such weekday from now; Monday is 0
        Clock.now_is = datetime.utcnow() + timedelta(days=(day - datetime.utcnow().weekday()) % 7, minutes=1)
        sent.clear()
        assert api.post("/api/internal/daily").json()["failed"] == 0
        return [m for m in sent if m[0].startswith("sum.")]
    choose = lambda v: api.put("/api/users/me/preferences", headers=rec, json={"summary_email": v}).json()["summary_email"]

    assert api.get("/api/users/me/preferences", headers=rec).json()["summary_email"] == "twice_weekly"
    assert run(1) == [] and choose("off") == "off" and run(3) == []  # not on a Tuesday, not when turned off
    assert choose("daily") == "daily" and api.put("/api/users/me/preferences", headers=rec, json={"summary_email": "hourly"}).status_code == 422
    core.users_collection.update_one({"email": "sum.r@test.dev"}, {"$set": {"summary_sent_at": datetime.utcnow() - timedelta(days=1)}})
    [(to, subject, body)] = run(datetime.utcnow().weekday())  # not to the recruiter who is not approved
    assert to == "sum.r@test.dev" and subject == "2 new applications for your jobs"
    assert "Backend Engineer\tAcme\t2 new\n3 applied, 2 waiting, 0 shortlisted, 0 accepted, 1 rejected" in body
    assert "Nobody Applied" not in body and ">Shortlisted</td>" in core.email_html(body)
    assert run(datetime.utcnow().weekday()) == []  # cron running twice sends once

    ago = lambda days: core.users_collection.update_one({"email": "sum.r@test.dev"}, {"$set": {"summary_sent_at": datetime.utcnow() - timedelta(hours=1) + timedelta(days=days)}})
    ago(0), core.resumes_collection.update_many({"applied_jobs": job_id}, {"$set": {f"applied_at.{job_id}": datetime.utcnow() - timedelta(days=9)}})
    Clock.now_is = None
    monday = (0 - datetime.utcnow().weekday()) % 7
    ago(monday - 1)
    assert [m[1] for m in run(0)] == ["2 people waiting for your answer"]  # nobody new: a reminder on Mondays only
    ago((1 - datetime.utcnow().weekday()) % 7 - 1)
    assert run(1) == []

    # An unread reply is news on any day; "every two weeks" means a Monday at least 12 days after the last one.
    uid = str(core.users_collection.find_one({"email": "sum.c1@test.dev"})["_id"])
    applications.add_message(job_id, uid, "candidate", "Yes, Tuesday works")
    ago((1 - datetime.utcnow().weekday()) % 7 - 1)
    [(_, subject, body2)] = run(1)
    assert subject == "1 unread reply from applicants" and "\n1 unread reply" in body2
    assert choose("biweekly") == "biweekly"
    ago(monday - 7)
    assert run(0) == []
    ago(monday - 14)
    assert len(run(0)) == 1

    stop = link_form(body, "summary_off")
    assert "<form" in api.get("/api/email/summary_off", params=stop).text
    assert api.post("/api/email/summary_off", params=stop).status_code == 200
    assert api.get("/api/users/me/preferences", headers=rec).json()["summary_email"] == "off"


def test_emails_have_a_branded_html_version(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, context): assert context.check_hostname and context.verify_mode == core.ssl.CERT_REQUIRED
        def login(self, *a): pass
        def send_message(self, msg): sent.append(msg)
    monkeypatch.setattr(core.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("MAIL_FROM", "IntelliHire <mail@test.dev>")
    monkeypatch.delenv("SMTP_USER", raising=False)
    site = "https://intellihire.test"
    monkeypatch.setattr(core, "APP_URL", site)
    body = (f"Hi <b>Jane</b>,\n\nJoin: https://meet.example/abc\nLook-alike: {site}.evil.com/x\n\n- first point\n\n"
            f"See your applications: {site}/candidate\n\nStop these emails: {site}/api/email/updates_off?u=1&sig=2")
    core.send_email("jane@test.dev", "You've been <shortlisted>", body)

    assert sent[0].get_body(("plain",)).get_content().rstrip("\n") == body  # the text version is unchanged
    page = sent[0].get_body(("html",)).get_content()
    assert f'{site}/logo.png' in page
    assert f'<a href="{site}/candidate" style="{core.BUTTON};color:#FFFFFF">See your applications</a>' in page  # our link: a button
    assert ">Unsubscribe</a>" in page and "updates_off?u=1&amp;sig=2" in page and "Stop these emails" not in page
    assert "&lt;b&gt;Jane&lt;/b&gt;" in page  # names and messages cannot add HTML
    assert 'Join: <a href="https://meet.example/abc" style="color:#121212">meet.example</a>' in page  # others' links stay plain
    assert f'Look-alike: <a href="{site}.evil.com/x" style="color:#121212">intellihire.test.evil.com</a>' in page
    board = core.email_html(core.board_row("Dev <b>\tx", "Acme\n\nx", "82% match") + "\nRead it on: https://jobs.example/1")
    assert "Dev &lt;b&gt; x<div" in board and "Acme x<br>" in board and "#8FDA99" in board  # one row, whatever was typed
    assert 'href="https://jobs.example/1"' in board and "Read it on jobs.example</a>" in board
    # mail apps show their own Unsubscribe button for these; the real links are too long for one 78-character line
    link = f"{site}/api/email/unsubscribe?u={'a' * 24}&sig={'b' * 64}"
    core.send_email("jane@test.dev", "Weekly jobs", f"Hi\n\nStop these emails: {link}")
    raw = sent[1].as_bytes().decode()
    assert f"List-Unsubscribe: <{link}>\n" in raw and "List-Unsubscribe-Post: List-Unsubscribe=One-Click\n" in raw
    assert "\nDate: " in raw and "@intellihire.test>\n" in raw
    core.send_email("jane@test.dev", "Reset", f"Reset it: {site}/reset-password?token=1")
    assert "List-Unsubscribe" not in sent[2]


def test_backup_holds_every_document_and_pdf():
    upload_resume(register("backup@test.dev"), "Python developer")
    import bson, io, subprocess, sys, tarfile
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backup.py")
    out = subprocess.run([sys.executable, script], cwd=os.path.dirname(core.UPLOAD_DIR), capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(out), mode="r:gz") as tar:
        names = tar.getnames()
        dumped = {m.name: len(bson.decode_all(tar.extractfile(m).read())) for m in tar.getmembers() if m.name.endswith(".bson")}
    assert dumped == {f"dump/{DB}/{n}.bson": core.db[n].count_documents({}) for n in core.db.list_collection_names()}
    pdfs = {"uploads/" + os.path.basename(r["file_path"]) for r in core.resumes_collection.find({"file_path": {"$exists": True}})
            if os.path.exists(r["file_path"])}  # one test deletes a PDF on purpose
    assert pdfs and pdfs <= set(names)  # every CV on the disk can be put back


def test_only_decisions_the_privacy_page_covers_are_learned_from(monkeypatch):
    from scripts import learn_weights
    rec = register("rlearn@test.dev", "recruiter")
    job = api.post("/api/jobs/", headers=rec, json={"title": "Python Developer", "company": "A", "description": JOB}).json()["job_id"]
    ids, people = {}, {}
    for name in ("yes", "no", "early", "waiting"):
        me = people[name] = register(f"learn-{name}@test.dev")
        ids[name] = upload_resume(me, f"{name} applicant. Python and Docker developer")
        assert api.post(f"/api/resumes/{ids[name]}/apply/{job}", headers=me).status_code == 200
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(jobs, "send_status_email", lambda *a: True)
        for name, status in (("yes", "shortlisted"), ("no", "rejected"), ("early", "rejected")):
            assert api.put(f"/api/jobs/{job}/candidates/{ids[name]}/status", headers=rec, json={"status": status}).status_code == 200
    after = learn_weights.LEARN_FROM + timedelta(days=1)
    for name in ("yes", "no", "waiting"):
        core.resumes_collection.update_one({"_id": core.oid(ids[name])}, {"$set": {f"status_at.{job}": after}})
    core.resumes_collection.update_one({"_id": core.oid(ids["early"])}, {"$set": {f"status_at.{job}": learn_weights.LEARN_FROM - timedelta(days=1)}})
    core.resumes_collection.insert_one({"user_id": "recruiter_upload", "job_id": job, "extracted_text": "Python", "skills": ["python"],
                                        "application_status": {job: "accepted"}, "status_at": {job: after}})  # that person has no account
    rows = [r for r in learn_weights.decisions() if r[2] == job]
    assert sorted(r[1] for r in rows) == [0, 1] and all(len(r[0]) == 5 for r in rows)
    assert "2 of 200 decisions" in learn_weights.main()
    # withdrawing and applying again keeps the day of the decision, and a decision on a withdrawn CV is not counted next to the new one
    def again(name, new_cv=None):
        assert api.post(f"/api/resumes/{ids[name]}/withdraw/{job}", headers=people[name]).status_code == 200
        ids[name] = upload_resume(people[name], new_cv) if new_cv else ids[name]
        assert api.post(f"/api/resumes/{ids[name]}/apply/{job}", headers=people[name]).json()["status"] == "rejected"
    again("early")
    again("no", "no applicant, second CV. Python and Docker developer")
    rows = [r for r in learn_weights.decisions() if r[2] == job]
    assert sorted(r[1] for r in rows) == [0, 1]


def test_recheck_gives_stored_data_the_skills_todays_rules_find():
    from scripts.recheck_skill import recheck
    me, other = register("recheck@test.dev"), register("recheck2@test.dev")
    rec = register("rrecheck@test.dev", "recruiter")
    rid = upload_resume(me, "Frontend developer. I spend less time on CSS bugs. Built React apps.")
    legit = upload_resume(other, "Frontend developer. Styled pages with Less CSS and React.")
    job = api.post("/api/jobs/", headers=rec, json={"title": "Frontend Developer", "company": "A",
                                                     "description": "Build React pages with CSS and Microsoft Excel. Less time in meetings."}).json()
    # what the old rule stored: "less" read from an everyday word
    core.resumes_collection.update_one({"_id": core.oid(rid)}, {"$push": {"skills": "less"}, "$set": {"skill_strength.less": 35.0}})
    core.jobs_collection.update_one({"_id": core.oid(job["job_id"])}, {"$push": {"required_skills": "less"},
                                                                                   "$set": {"must_have_skills": ["css", "ms excel"]}})
    core.users_collection.update_one({"email": "recheck@test.dev"}, {"$set": {"learned_skills": ["ms excel"]}})  # once a skill apart from Excel
    app = api.post("/api/applications", headers=me, json={"title": "UI Developer", "company": "B",
                                                         "description": "Style React pages with Less CSS and Sass."}).json()
    assert "less" in app["match"]["matched_skills"]  # scored while the resume wrongly had it

    # stored before Redux was on the list, and a long CV whose "less" was on a page that is not stored
    core.resumes_collection.update_one({"_id": core.oid(legit)}, {"$set": {"extracted_text": "Styled pages with Less CSS and React, Redux."}})
    long = upload_resume(other, "Frontend developer with React.")
    core.resumes_collection.update_many({"_id": {"$in": [core.oid(legit), core.oid(long)]}}, {"$unset": {"file_path": ""}})  # else the PDF is read again
    core.resumes_collection.update_one({"_id": core.oid(long)}, {"$set": {"extracted_text": ("React " * 2000)[:nlp.KEPT_TEXT_CHARS]},
                                                                      "$push": {"skills": {"$each": ["less", "ms excel"]}}})

    core.resumes_collection.update_one({"_id": core.oid(rid)}, {"$set": {"extracted_text": "javascript.rao@mail.com",  # stored text was changed then
                                                                         "job_scores": {job["job_id"]: {"score": 99}}}})  # scored since the deploy
    changed = recheck()
    assert "Built React apps" in core.resumes_collection.find_one({"_id": core.oid(rid)})["extracted_text"]
    assert changed["resumes"] >= 1 and changed["jobs"] >= 1 and changed["tracked_jobs_rescored"] >= 1
    wrong = core.resumes_collection.find_one({"_id": core.oid(rid)})
    assert "less" not in wrong["skills"] and "less" not in wrong["skill_strength"] and "job_scores" not in wrong
    assert "less" in core.resumes_collection.find_one({"_id": core.oid(legit)})["skills"]  # really written: kept
    now = core.resumes_collection.find_one({"_id": core.oid(legit)})
    assert "redux" in now["skills"] and now["skill_strength"]["redux"] >= 35
    assert {"less", "excel"} <= (kept := set(core.resumes_collection.find_one({"_id": core.oid(long)})["skills"])) and "ms excel" not in kept
    assert recheck()["resumes"] == 0  # a second run finds nothing left to change
    posted = core.jobs_collection.find_one({"_id": core.oid(job["job_id"])})
    assert "less" not in posted["required_skills"] and posted["must_have_skills"] == ["css", "excel"]
    assert core.users_collection.find_one({"email": "recheck@test.dev"})["learned_skills"] == ["excel"]
    assert "less" in api.get(f"/api/applications/{app['id']}", headers=me).json()["match"]["missing_skills"]


def applied(tag, job=None, cv="Python developer."):
    """A recruiter with one job and a candidate who applied to it."""
    cand, rec = register(f"{tag}.c@test.dev"), register(f"{tag}.r@test.dev", "recruiter")
    job_id = api.post("/api/jobs/", headers=rec, json={"title": "Backend Engineer", "company": "Acme", "description": JOB, **(job or {})}).json()["job_id"]
    resume_id = upload_resume(cand, cv)
    assert api.post(f"/api/resumes/{resume_id}/apply/{job_id}", headers=cand).status_code == 200
    return cand, rec, job_id, resume_id


def test_messages_are_answered_on_the_site_only(monkeypatch):
    sent = []
    monkeypatch.setattr(digest, "email_configured", lambda: True)
    monkeypatch.setattr(digest, "send_email", lambda to, subject, body: sent.append(to))
    cand, rec, job_id, resume_id = applied("msg")
    other = register("msg.x@test.dev")
    app = api.get("/api/applications", headers=cand).json()[0]
    mine, theirs = f"/api/applications/{app['id']}/messages", f"/api/jobs/{job_id}/candidates/{resume_id}/message"
    row = lambda: api.get(f"/api/jobs/{job_id}/candidates", headers=rec).json()["candidates"][0]

    assert api.post(mine, headers=cand, json={"message": "Hello?"}).status_code == 403  # the recruiter writes first
    sent.clear()
    assert api.post(theirs, headers=rec, json={"message": "Free on Tuesday?"}).status_code == 200 and sent == ["msg.c@test.dev"]
    assert api.get("/api/applications", headers=cand).json()[0]["unread"] == 1
    assert [m["text"] for m in api.get(mine, headers=cand).json()] == ["Free on Tuesday?"]
    assert api.get("/api/applications", headers=cand).json()[0]["unread"] == 0  # opened, so read
    assert api.post(mine, headers=cand, json={"message": " Yes, at 10 "}).status_code == 201
    assert sent == ["msg.c@test.dev"]  # a reply never emails the recruiter
    assert (row()["messages"], row()["unread"]) == (2, 1) and api.get("/api/jobs/", headers=rec).json()[0]["unread"] == 1
    assert [(m["from"], m["text"]) for m in api.get(theirs + "s", headers=rec).json()] == [("recruiter", "Free on Tuesday?"), ("candidate", "Yes, at 10")]
    assert row()["unread"] == 0

    # Removed from the tracker while the application is still open: the next message brings the row back.
    api.delete(f"/api/applications/{app['id']}", headers=cand)
    assert api.get("/api/applications", headers=cand).json() == []
    api.post(theirs, headers=rec, json={"message": "See you then"})
    app = api.get("/api/applications", headers=cand).json()[0]
    mine = f"/api/applications/{app['id']}/messages"
    assert (app["unread"], app["decision"]) == (1, "pending") and app["match"] and len(api.get(mine, headers=cand).json()) == 3

    assert api.get(mine, headers=other).status_code == 404 and api.get(theirs + "s", headers=other).status_code == 403
    assert api.post(mine, headers=cand, json={"message": "   "}).status_code == 422
    monkeypatch.setattr(applications, "MESSAGE_DAILY_LIMIT", 1)
    assert api.post(mine, headers=cand, json={"message": "More"}).status_code == 429
    monkeypatch.undo()
    api.post(mine, headers=cand, json={"message": "Unread"})
    api.post(f"/api/resumes/{resume_id}/withdraw/{job_id}", headers=cand)
    assert api.get("/api/jobs/", headers=rec).json()[0]["unread"] == 0  # nothing the recruiter could open
    assert api.post(mine, headers=cand, json={"message": "Still here"}).status_code == 409
    api.delete(f"/api/jobs/{job_id}", headers=rec)
    assert core.messages_collection.count_documents({"job_id": job_id}) == 0


def test_a_closed_job_keeps_its_applicants_and_a_deleted_one_its_decisions(monkeypatch):
    sent = []
    monkeypatch.setattr(digest, "email_configured", lambda: True)
    monkeypatch.setattr(digest, "send_email", lambda to, subject, body: sent.append(subject))
    monkeypatch.setattr(jobs, "email_status_later", lambda *a: None)  # still inside the Undo time
    cand, rec, job_id, resume_id = applied("close")
    late = register("close.late@test.dev")
    late_cv = upload_resume(late, "Python developer.")
    recommended = lambda who, cv: [j["job_id"] for j in api.get(f"/api/resumes/{cv}/recommendations", headers=who).json()["recommendations"]]
    close = lambda on: api.put(f"/api/jobs/{job_id}/closed", headers=rec, json={"closed": on})

    assert api.put(f"/api/jobs/{job_id}/closed", headers=register("close.x@test.dev", "recruiter"), json={"closed": True}).status_code == 404
    assert close(True).json()["closed_at"] and job_id not in recommended(late, late_cv) and job_id in recommended(cand, resume_id)
    assert api.post(f"/api/resumes/{late_cv}/apply/{job_id}", headers=late).status_code == 409
    assert api.get("/api/applications", headers=cand).json()[0]["job_closed"] is True
    assert api.put(f"/api/jobs/{job_id}/candidates/{resume_id}/status", headers=rec, json={"status": "shortlisted"}).status_code == 200
    assert close(False).json()["closed_at"] is None and job_id in recommended(late, late_cv)

    sent.clear()
    assert api.delete(f"/api/jobs/{job_id}", headers=rec).status_code == 200
    assert len(sent) == 1 and "shortlisted" in sent[0]  # the email that was still waiting
    app = api.get("/api/applications", headers=cand).json()[0]
    assert (app["status"], app["decision"], app["last_decision"]) == ("interview", "closed", "shortlisted")


def test_must_have_skills_and_years_count_in_the_score():
    cand, rec, job_id, resume_id = applied("must", {"experience_required": "3+ years"}, "Dev\nExperience\nAcme, Jan 2020 - Dec 2020\nPython services")
    row = lambda: api.get(f"/api/jobs/{job_id}/candidates", headers=rec).json()["candidates"][0]
    before = row()
    assert before["years"] == {"asked": 3, "has": 1.0} and before["parts"]["years"] == -10
    put = lambda body: api.put(f"/api/jobs/{job_id}", headers=rec, json=body).json()
    assert put({"must_have_skills": ["docker", "cobol"]})["must_have_skills"] == ["docker"]  # only what the job asks for
    after = row()
    assert after["similarity_score"] < before["similarity_score"] and "docker" in after["missing_skills"]
    app = api.get("/api/applications", headers=cand).json()[0]
    assert app["match"]["score"] == after["similarity_score"] and app["match"]["must_have"] == ["docker"]
    # taken back, and scored again with a new resume: the job still asks for them
    api.post(f"/api/resumes/{resume_id}/withdraw/{job_id}", headers=cand)
    api.post("/api/applications/rescore", headers=cand)
    again = api.get("/api/applications", headers=cand).json()[0]
    assert again["decision"] == "withdrawn" and again["match"]["must_have"] == ["docker"] and again["match"]["score"] == app["match"]["score"]
    assert put({"description": "Python developer"})["must_have_skills"] == []  # the new text does not ask for Docker


def test_an_older_resume_can_be_used_again():
    me = register("active@test.dev")
    old, new = upload_resume(me, "Python Docker AWS developer"), upload_resume(me, "Sales and CRM executive")
    app = api.post("/api/applications", headers=me, json={"title": "Backend Engineer", "company": "Acme", "description": JOB}).json()
    uid = str(core.users_collection.find_one({"email": "active@test.dev"})["_id"])
    active = lambda: [r["resume_id"] for r in api.get(f"/api/users/{uid}/resumes", headers=me).json() if r["active"]]
    assert active() == [new]
    assert api.put(f"/api/resumes/{old}/active", headers=register("active.x@test.dev")).status_code == 404
    assert api.put(f"/api/resumes/{old}/active", headers=me).status_code == 200 and active() == [old]
    [change] = api.post("/api/applications/rescore", headers=me).json()["changes"]
    assert change["after"] > app["match"]["score"]
    api.delete(f"/api/resumes/{old}", headers=me)
    assert active() == [new]  # deleted: back to the newest
    api.put(f"/api/resumes/{new}/active", headers=me)
    newest = upload_resume(me, "Python developer")
    assert active() == [newest]  # a new upload takes over


def test_email_change_needs_the_password_and_the_new_inbox(monkeypatch):
    sent = []
    monkeypatch.setattr(auth, "email_configured", lambda: True)
    monkeypatch.setattr(auth, "send_email", lambda to, subject, body: sent.append((to, body)))
    monkeypatch.setattr(auth, "PASSWORD_CHECKS_PER_DAY", 6)
    me = register("old.mail@test.dev")
    register("in-use@test.dev")
    core.users_collection.update_one({"email": "old.mail@test.dev"}, {"$set": {"google_sub": "g9"}})
    ask = lambda email, password="secret123": api.put("/api/users/me/email", headers=me, json={"email": email, "password": password})
    sent.clear()
    assert ask("new.mail@test.dev", "wrong").status_code == 400 and ask("x1,victim@site.com").status_code == 422 and not sent
    assert ask("x1:victim@site.com").status_code == ask("=?utf-8?q?victim?=@site.com").status_code == 422 and not sent  # these reach victim@ too
    known, free = ask("in-use@test.dev"), ask("new.mail@test.dev")
    assert known.status_code == free.status_code == 200 and "token=" not in sent[0][1]  # the answer does not tell who has an account
    token = sent[1][1].split("token=")[1].split()[0]
    assert "<form" in api.get("/api/email-change", params={"token": token}).text  # a mail scanner opening it changes nothing
    assert api.get("/api/users/me", headers=me).json()["email"] == "old.mail@test.dev"
    assert api.post("/api/email-change", params={"token": token}).status_code == 200
    now = api.get("/api/users/me", headers=me).json()
    assert now["email"] == "new.mail@test.dev" and now["google_linked"] is False
    assert sent[-1][0] == "old.mail@test.dev"  # the old address hears about it
    assert api.post("/api/email-change", params={"token": token}).status_code == 400  # single use
    # guessing the password with a stolen session stops after a few tries, also on the other forms
    codes = [api.request("DELETE", "/api/users/me", headers=me, json={"email": "new.mail@test.dev", "password": "guess"}).status_code for _ in range(4)]
    assert codes[-1] == 429 and codes[0] == 400
    # a request over the daily limit sends nothing, so the link sent before must go on working
    monkeypatch.setattr(auth, "EMAIL_CHANGES_PER_DAY", 1)
    me = register("capped.mail@test.dev")
    assert ask("capped.new@test.dev").status_code == 200 and ask("capped.new@test.dev").status_code == 429
    assert api.get("/api/email-change", params={"token": sent[-1][1].split("token=")[1].split()[0]}).status_code == 200


def test_old_links_and_withdrawn_approvals_stop_working(monkeypatch):
    me = register("links@test.dev")
    user = core.users_collection.find_one({"email": "links@test.dev"})
    monkeypatch.setattr(auth, "email_configured", lambda: True)
    sent = []
    monkeypatch.setattr(auth, "send_email", lambda to, subject, body: sent.append(body))
    api.post("/api/auth/forgot-password", json={"email": "links@test.dev"})
    token = sent[-1].split("token=")[1].split()[0]
    assert api.put("/api/users/me/password", headers=me, json={"current_password": "secret123", "new_password": "newpass99"}).status_code == 200
    assert api.post("/api/auth/reset-password", json={"token": token, "password": "thief1234"}).status_code == 400

    # signing up again at once with the other role: the link already sent makes that account
    sent.clear()
    up = lambda role: api.post("/api/auth/register", json={"email": "role@test.dev", "name": "  Asha ", "role": role})
    up("candidate"), up("recruiter")
    token = sent[0].split("token=")[1].split()[0]
    assert len(sent) == 1 and api.post("/api/auth/sign-up-role", json={"token": token}).json() == {"role": "recruiter"}
    assert api.post("/api/auth/confirm-sign-up", json={"token": token, "password": "secret123"}).json()["user"]["role"] == "recruiter"
    assert api.post("/api/auth/register", json={"email": "blank@test.dev", "name": "   ", "role": "candidate"}).status_code == 422

    cand, rec, job_id, resume_id = applied("unapprove")
    assert api.post(f"/api/resumes/{resume_id}/apply/{job_id.upper()}", headers=cand).status_code == 400  # the same job, not another one
    core.users_collection.update_one({"email": "unapprove.r@test.dev"}, {"$set": {"approved": False}})
    for method, path, body in (("GET", f"/jobs/{job_id}/candidates", None), ("PUT", f"/jobs/{job_id}", {"title": "x"}),
                               ("PUT", f"/jobs/{job_id}/candidates/{resume_id}/status", {"status": "accepted"})):
        assert api.request(method, "/api" + path, headers=rec, json=body).status_code == 403
    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=rec).status_code == 404
    assert api.get("/api/jobs/", headers=rec).status_code == 200  # their own list still opens


def test_interview_reminder_goes_out_once_the_day_before(monkeypatch):
    sent = []
    monkeypatch.setattr(digest, "email_configured", lambda: True)
    monkeypatch.setattr(digest, "send_email", lambda to, subject, body: sent.append((to, subject, body)))
    me = register("remind@test.dev")
    app = api.post("/api/applications", headers=me, json={"title": "Analyst", "company": "Acme"}).json()
    at = lambda when: api.patch(f"/api/applications/{app['id']}", headers=me, json={"interview_at": when})
    at("2026-12-25T12:30:00Z")  # 18:00 in India
    morning = datetime(2026, 12, 24, 3, 0)
    assert digest.interview_reminders(morning - timedelta(days=1)) == 0  # two days before
    assert digest.interview_reminders(morning) == 1 and digest.interview_reminders(morning) == 0
    assert sent[0][1] == "Your interview is tomorrow: Analyst at Acme" and "18:00 (India time)" in sent[0][2]
    at("2026-12-24T05:00:00Z")  # moved: a new reminder
    assert digest.interview_reminders(morning) == 1 and "is today at 10:30" in sent[-1][2]
    api.put("/api/users/me/preferences", headers=me, json={"application_emails": False})
    at("2026-12-24T09:00:00Z")
    digest.interview_reminders(morning)
    assert len(sent) == 2  # turned off

    # Rejected, or withdrawn, and not back in the tracker since: no reminder.
    for name, stop in (("remind.no", lambda cand, rec, job, cv: api.put(f"/api/jobs/{job}/candidates/{cv}/status", headers=rec, json={"status": "rejected"})),
                       ("remind.out", lambda cand, rec, job, cv: api.post(f"/api/resumes/{cv}/withdraw/{job}", headers=cand))):
        cand, *rest = applied(name)
        app = api.get("/api/applications", headers=cand).json()[0]
        api.patch(f"/api/applications/{app['id']}", headers=cand, json={"interview_at": "2026-12-24T09:00:00Z"})
        assert stop(cand, *rest).status_code == 200
        sent.clear()
        assert digest.interview_reminders(morning) == 0 and sent == [], name


def test_job_boards_that_are_down_are_not_no_matches(monkeypatch):
    async def down(self, url, params=None, **kwargs):
        return httpx.Response(503)
    monkeypatch.setattr(httpx.AsyncClient, "get", down)
    me = register("boards@test.dev")
    rid = upload_resume(me, "Python developer")
    url = f"/api/resumes/{rid}/live-jobs"
    assert api.get(url, headers=me, params={"location": "gb"}).status_code == 502
    assert "live_job_cache" not in core.resumes_collection.find_one({"_id": core.oid(rid)})
    assert api.get("/api/users/me", headers=me).json()["market"] == "gb"  # the choice outlives the resume
    async def none(skills, location="in"): return []
    monkeypatch.setattr(live_jobs, "fetch_live_jobs", none)
    monkeypatch.setattr(live_jobs, "SEARCHES_PER_DAY", 1)
    assert api.get(url, headers=me, params={"location": "us"}).status_code == 200
    assert api.get(url, headers=me, params={"location": "in"}).status_code == 429  # switching countries skips the 10-minute wait


def test_tracker_edges(monkeypatch):
    cand, rec, job_id, resume_id = applied("edge")
    app = lambda: next(a for a in api.get("/api/applications", headers=cand).json() if a.get("job_id"))
    api.put(f"/api/jobs/{job_id}", headers=rec, json={"location": "Pune"})
    assert app()["location"] == "Pune"
    api.patch(f"/api/applications/{app()['id']}", headers=cand, json={"location": "Goa", "notes": "call"})
    assert (app()["location"], app()["notes"]) == ("Pune", "call")  # the recruiter's job, the candidate's notes

    link = {"title": "Dev", "company": "B", "url": "https://x.dev/edge", "description": "Python developer"}
    api.post("/api/applications", headers=cand, json=link)
    monkeypatch.setattr(applications, "MAX_APPLICATIONS", 2)
    assert api.post("/api/applications", headers=cand, json={**link, "status": "applied"}).status_code == 201  # full, but it is already in it

    # A job withdrawn just before a new upload is scored again with that upload.
    score = app()["match"]["score"]
    api.post(f"/api/resumes/{resume_id}/withdraw/{job_id}", headers=cand)
    upload_resume(cand, "Python Docker PostgreSQL AWS Kubernetes backend engineer")
    assert "Backend Engineer" in [c["title"] for c in api.post("/api/applications/rescore", headers=cand).json()["changes"]] and app()["match"]["score"] > score

    # Nothing missing in the tracked jobs is good news, not a reason to guess from the resume.
    me = register("nogaps@test.dev")
    upload_resume(me, "Python developer")
    api.post("/api/applications", headers=me, json={"title": "Dev", "company": "A", "description": "Python developer"})
    assert api.get("/api/learning-plan", headers=me).json() == {"source": "tracker", "skills": []}

    # Feedback for a practice interview that was replaced meanwhile is not written into the new one.
    aid = api.get("/api/applications", headers=me).json()[0]["id"]
    interview = lambda at: {"questions": [{"question": "Q", "focus": "f", "answer": None, "feedback": None}], "created_at": at}
    core.applications_collection.update_one({"_id": core.oid(aid)}, {"$set": {"interview": interview(datetime(2026, 1, 1))}})
    def slow(*a, **k):
        core.applications_collection.update_one({"_id": core.oid(aid)}, {"$set": {"interview": interview(datetime(2026, 1, 2))}})
        return applications.AnswerFeedback(score=7, strengths=[], improvements=[], sample_answer="s")
    monkeypatch.setattr(applications, "ai_json", slow)
    assert api.post(f"/api/applications/{aid}/interview/0/answer", headers=me, json={"answer": "x"}).status_code == 409
    assert api.get(f"/api/applications/{aid}", headers=me).json()["interview"]["questions"][0]["answer"] is None


def test_a_cv_of_a_deleted_job_or_account_does_not_stay(monkeypatch):
    rec = register("gone.r@test.dev", "recruiter")
    job_id = api.post("/api/jobs/", headers=rec, json={"title": "Dev", "company": "A", "description": "Python"}).json()["job_id"]
    files, real = lambda: set(os.listdir(core.UPLOAD_DIR)), nlp.read_resume_pdf
    before = files()
    doc = fitz.open()
    doc.new_page().insert_text((50, 72), "Python developer")
    def deleted_meanwhile(module, remove):
        def read(content):
            result = real(content)
            remove()
            return result
        monkeypatch.setattr(module, "read_resume_pdf", read)
    deleted_meanwhile(jobs, lambda: jobs.remove_job(job_id))
    r = api.post(f"/api/jobs/{job_id}/upload-candidates", headers=rec, files={"files": ("cv.pdf", doc.tobytes(), "application/pdf")})
    assert r.status_code == 404 and files() == before and not core.resumes_collection.find_one({"job_id": job_id})
    me = register("gone.c@test.dev")
    deleted_meanwhile(resumes, lambda: core.users_collection.delete_one({"email": "gone.c@test.dev"}))
    assert api.post("/api/upload-resume/", headers=me, files={"file": ("cv.pdf", doc.tobytes(), "application/pdf")}).status_code == 404
    assert files() == before
    # and one that could not be saved: without a row nothing would ever delete its file
    monkeypatch.setattr(resumes, "read_resume_pdf", real)
    def down(doc): raise ConnectionError("database down")
    monkeypatch.setattr(core.resumes_collection, "insert_one", down)
    with pytest.raises(ConnectionError):
        api.post("/api/upload-resume/", headers=register("gone.d@test.dev"), files={"file": ("cv.pdf", doc.tobytes(), "application/pdf")})
    assert files() == before


def test_a_slow_ai_answer_counts_against_the_daily_limit(monkeypatch):
    from fastapi import HTTPException
    from pydantic import BaseModel
    class Out(BaseModel):
        ok: bool
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(core.time, "sleep", lambda s: None)
    used = lambda: (core.ai_usage_collection.find_one({"_id": f"slow-ai:{datetime.utcnow():%Y-%m-%d}"}) or {}).get("count", 0)
    def ask(error):
        def post(*a, **k): raise error
        monkeypatch.setattr(core.httpx, "post", post)
        with pytest.raises(HTTPException), core.ai_quota({"id": "slow-ai"}):
            core.ai_json("hi", Out)
        return used()
    assert ask(httpx.ReadTimeout("slow")) == 1  # Google did the work
    assert ask(httpx.ConnectError("down")) == 1  # nothing was used
    core.note_failure("email", "550 <jane@test.dev>: refused")
    assert "jane" not in core.failures_collection.find_one({"source": "email"})["last_error"]
