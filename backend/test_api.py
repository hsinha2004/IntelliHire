"""API tests against a real MongoDB, using the throwaway `intellihire_test` database.
Local: `docker run -d -p 27017:27017 mongo:7`, then `python -m pytest` from backend/. Skipped when no MongoDB answers."""
import os
import time

os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017/?serverSelectionTimeoutMS=1500")
os.environ["MONGO_DB"] = "intellihire_test"

import fitz  # noqa: E402
import pytest  # noqa: E402
from pymongo import MongoClient  # noqa: E402

try:
    MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=1500).admin.command("ping")
except Exception:
    pytest.skip("MongoDB is not reachable", allow_module_level=True)

from fastapi.testclient import TestClient  # noqa: E402

import core  # noqa: E402
import main  # noqa: E402
from routes import applications, auth  # noqa: E402

api = TestClient(main.app)
JOB = ("We are hiring a backend engineer to build Python APIs with Docker and PostgreSQL on AWS. "
       "You will design services, write tests and work with Kubernetes in production.")


@pytest.fixture(autouse=True, scope="module")
def clean_db():
    core.client.drop_database("intellihire_test")
    yield
    core.client.drop_database("intellihire_test")


def register(email, role="candidate"):
    r = api.post("/api/auth/register", json={"email": email, "name": "Test", "password": "secret123", "role": role})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def upload_resume(headers, text):
    doc = fitz.open()
    doc.new_page().insert_text((50, 72), text)
    r = api.post("/api/upload-resume/", headers=headers, files={"file": ("cv.pdf", doc.tobytes(), "application/pdf")})
    assert r.status_code == 200, r.text
    return r.json()["resume_id"]


def test_tracker_crud_and_ownership():
    me, other = register("a@test.dev"), register("b@test.dev")
    r = api.post("/api/applications", headers=me, json={"title": "Backend Engineer", "company": "Acme", "url": "https://x.dev/1"})
    assert r.status_code == 201 and r.json()["match"] is None  # no resume yet, nothing to score
    app_id = r.json()["id"]

    assert api.post("/api/applications", headers=me, json={"title": "Dup", "company": "Acme", "url": "https://x.dev/1"}).status_code == 409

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
    assert api.post("/api/applications/rescore", headers=me).json() == {"updated": 1}
    history = api.get(f"/api/applications/{app['id']}", headers=me).json()["score_history"]
    assert len(history) == 2 and history[1]["score"] > history[0]["score"]
    # saving notes with the same description must not add a score point
    api.patch(f"/api/applications/{app['id']}", headers=me, json={"notes": "n", "description": JOB})
    assert len(api.get(f"/api/applications/{app['id']}", headers=me).json()["score_history"]) == 2

    fake = applications.TailoredResume(summary="s", bullets=[], keywords_to_add=[], cover_letter="c")
    monkeypatch.setattr(applications, "groq_json", lambda *a, **k: fake)
    monkeypatch.setattr(core, "AI_DAILY_LIMIT", 6)
    for _ in range(6):
        assert api.post(f"/api/applications/{app['id']}/tailor", headers=me).status_code == 200
    assert len(api.get(f"/api/applications/{app['id']}", headers=me).json()["tailored"]) == applications.MAX_TAILORED_VERSIONS
    assert "tailored" not in api.get("/api/applications", headers=me).json()[0]  # list stays light
    assert api.post(f"/api/applications/{app['id']}/tailor", headers=me).status_code == 429  # daily cap

    # A failed generation does not use up the quota.
    def broken(*a, **k):
        raise core.HTTPException(status_code=502, detail="down")
    monkeypatch.setattr(applications, "groq_json", broken)
    monkeypatch.setattr(core, "AI_DAILY_LIMIT", 8)
    for _ in range(3):
        assert api.post(f"/api/applications/{app['id']}/tailor", headers=me).status_code == 502
    monkeypatch.setattr(applications, "groq_json", lambda *a, **k: fake)
    assert api.post(f"/api/applications/{app['id']}/tailor", headers=me).status_code == 200


def test_resume_pdf_only_for_owner_and_recruiters_it_applied_to():
    cand = register("e@test.dev")
    rec_a, rec_b = register("ra@test.dev", "recruiter"), register("rb@test.dev", "recruiter")
    resume_id = upload_resume(cand, "Jane Doe Python developer.")
    job = api.post("/api/jobs/", headers=rec_a, json={"title": "Dev", "company": "A", "description": "Python developer"}).json()

    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=cand).status_code == 200
    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=rec_a).status_code == 404  # not applied yet
    api.post(f"/api/resumes/{resume_id}/apply/{job['job_id']}", headers=cand)
    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=rec_a).status_code == 200
    assert api.get(f"/api/resumes/{resume_id}/pdf", headers=rec_b).status_code == 404

    # Job text is capped so one posting cannot stall scoring for everyone.
    huge = {"title": "Dev", "company": "A", "description": "x " * 20000}
    assert api.post("/api/jobs/", headers=rec_a, json=huge).status_code == 422


def test_email_is_case_insensitive():
    register("Mixed.Case@Test.dev")
    assert api.post("/api/auth/login", data={"username": "mixed.case@test.dev ", "password": "secret123"}).status_code == 200
    r = api.post("/api/auth/register", json={"email": "MIXED.case@test.dev", "name": "T", "password": "secret123", "role": "candidate"})
    assert r.status_code == 400


def test_password_reset_signs_out_old_sessions(monkeypatch):
    old = register("d@test.dev")
    assert api.post("/api/auth/forgot-password", json={"email": "d@test.dev"}).status_code == 503  # no SMTP configured

    sent = []
    monkeypatch.setattr(auth, "email_configured", lambda: True)
    monkeypatch.setattr(auth, "send_email", lambda to, subject, body: sent.append(body))
    assert api.post("/api/auth/forgot-password", json={"email": "nobody@test.dev"}).status_code == 200
    assert sent == []  # same answer, but no email for unknown addresses

    api.post("/api/auth/forgot-password", json={"email": "d@test.dev"})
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
