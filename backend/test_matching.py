"""Run from backend/: `python -m pytest`.
Needs the model download, not a database: without MONGO_URI, Mongo points at a dead port so import does not hang."""
import os

os.environ.setdefault("MONGO_URI", "mongodb://localhost:1/?serverSelectionTimeoutMS=200")
os.environ.setdefault("MONGO_DB", "intellihire_test")
import core  # noqa: E402
from nlp import nlp_pipeline  # noqa: E402

RESUME = "Jane Doe\nSenior Backend Engineer\nExperience\nBuilt Python and Docker services on AWS."
JOB = "We are hiring a senior engineer with python, docker and aws experience."


def test_symbol_skills_are_found():
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Built tools in C++, C# and .NET with Node.js."))
    assert {"c++", "c#", ".net", "nodejs"} <= set(found)
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Scikit-learn, sk-learn, CI/CD, TCP IP"))
    assert {"scikit-learn", "ci/cd", "tcp/ip"} <= set(found)


def test_prerequisite_gives_credit_but_skill_stays_missing():
    r = nlp_pipeline.calculate_semantic_skill_match({"python", "django"}, {"python"})
    assert r["matched_skills"] == ["python"] and r["missing_skills"] == ["django"]
    assert r["skill_match_ratio"] == round(min(1.0, 1.5 / (2 * 0.8)), 4)  # half credit kept


def test_everyday_words_are_not_skills():
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Led R&D and the go-to-market plan. Mr. R. Shah"))
    assert not {"go", "r"} & set(found)
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Services in Golang; analysis in R programming"))
    assert {"go", "r"} <= set(found)
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Participant, Adobe India Hackathon 2025."))
    assert "adobe" not in found  # a company, not a tool
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Designed screens in Adobe XD and Adobe Photoshop."))
    assert {"adobe", "photoshop"} <= set(found)
    found = nlp_pipeline.extract_skills("Analyst, SAP Labs India; Salesforce Inc. Hackathon; intern at Tableau.")
    assert not {"sap", "salesforce", "tableau"} & set(found)  # employers, not tools
    found = nlp_pipeline.extract_skills("Skills: Tableau, SAP, Salesforce CRM, HubSpot.")
    assert {"tableau", "sap", "salesforce", "hubspot"} <= set(found)
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Built a Sales Dashboard; ran model training for the sales team."))
    assert not {"sales", "training"} & set(found)
    assert "less" not in nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("You'll spend less time in meetings."))
    assert "less" in nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Styled pages with Sass and Less CSS."))


def test_huge_scanned_page_is_rendered_small(monkeypatch, tmp_path):
    import pymupdf as fitz
    from nlp import MAX_OCR_SIDE_PX
    doc = fitz.open()
    for _ in range(4):
        doc.new_page(width=14400, height=14400)  # blank, so OCR runs; at 2x this would be a 2.5 GB image
    doc.save(tmp_path / "big.pdf")
    seen = []
    monkeypatch.setattr(nlp_pipeline, "_ocr_reader", type("R", (), {"readtext": lambda s, img, **k: seen.append(img.shape) or []})())
    nlp_pipeline.extract_text_from_pdf(str(tmp_path / "big.pdf"))
    assert len(seen) == 2  # only the first pages are read with OCR
    assert max(seen[0][:2]) <= MAX_OCR_SIDE_PX


def test_fresher_filter_matches_whole_words():
    from routes.live_jobs import is_fresher_role
    assert not is_fresher_role("Senior Data Engineer")
    assert is_fresher_role("Frontend Developer, Headless Commerce")
    assert is_fresher_role("Graduate Engineer - Leading AI startup")
    assert not is_fresher_role("AWS Devops Engineer | 5-8 Years Exp| IST Time")
    assert not is_fresher_role("AWS Data Engineer|7+ YEARS EXPERIENCE|REMOTE")
    assert is_fresher_role("Python Developer (0-3 years)") and is_fresher_role("Backend Engineer, 1+ yrs")


def test_exact_skills_give_full_ratio():
    r = nlp_pipeline.match_resume_to_job(RESUME, JOB, ["python", "docker", "aws"], ["python", "docker", "aws"])
    assert r["skill_match_ratio"] == 100.0


def test_seniority_bonus_applies():
    # Low skill overlap keeps the score under the 100 cap, so the +5 bonus is visible.
    job_skills = ["python", "kubernetes", "rust", "go", "java"]
    senior = nlp_pipeline.match_resume_to_job(RESUME, JOB, ["python"], job_skills)
    junior = nlp_pipeline.match_resume_to_job(RESUME, JOB.replace("senior", "junior"), ["python"], job_skills)
    assert senior["similarity_score"] - junior["similarity_score"] >= 3


def test_no_overlap_is_penalised():
    r = nlp_pipeline.match_resume_to_job("Pastry chef, sourdough and cakes.", JOB, ["baking"], ["kubernetes"])
    assert r["skill_match_ratio"] == 0.0
    assert r["similarity_score"] < 30


def test_section_headings_are_whole_words():
    cv = "Asha Rao\nasha@mail.com | github.com/asharao\nBackend developer\nSKILLS\nFrameworks: Django, Flask\nEXPERIENCE\nBuilt APIs"
    s = nlp_pipeline.extract_sections(cv)
    assert "Backend developer" in s["header"]  # a GitHub link is not a Projects heading
    assert "Frameworks" in s["skills"] and "Frameworks" not in s["experience"]  # "work" inside a word is not a heading


def test_title_bonus_needs_a_real_title_word():
    cv = "Asha Rao\nPython and SQL developer, international team\nSKILLS\nPython"
    jd = "Feed the animals and clean their enclosures."
    score = lambda title: nlp_pipeline.match_resume_to_job(cv, jd, ["python"], ["python"], title)["similarity_score"]
    assert score("Zookeeper and Carer") == score("Zookeeper")  # "and" is filler
    assert score("Intern Zookeeper") == score("Zookeeper")  # "intern" is not inside "international"
    assert score("Python Zookeeper") > score("Zookeeper")


def test_missing_skills_rule_out_a_perfect_score():
    skills = ["python", "docker", "aws", "sql", "git"]
    r = nlp_pipeline.match_resume_to_job(RESUME, JOB, skills[:4], skills, "Senior Backend Engineer")
    assert r["missing_skills"] == ["git"] and r["similarity_score"] <= 95


def test_password_hash_round_trip():
    stored = core.hash_password("hunter22")
    assert core.verify_password("hunter22", stored)
    assert not core.verify_password("hunter23", stored)


def test_token_round_trip_and_tamper():
    token = core.make_token("64b000000000000000000001")
    assert core.read_token(token) == "64b000000000000000000001"
    user_part, rest = token.split(".", 1)
    assert core.read_token("64b000000000000000000002." + rest) is None
    assert core.read_token(token[:-1] + ("0" if token[-1] != "0" else "1")) is None
    assert core.read_token("") is None


def test_score_parts_add_up_to_the_score():
    # one of three skills: under every cap, and not the no-skills penalty
    r = nlp_pipeline.match_resume_to_job(RESUME, JOB, ["python"], ["python", "rust", "go"], "Backend Engineer")
    p = r["parts"]
    assert p["title"] == 8 and p["level"] == 5  # "backend" in the header, "senior" in both
    assert abs(sum(p.values()) - r["similarity_score"]) <= 2  # each part is rounded on its own
