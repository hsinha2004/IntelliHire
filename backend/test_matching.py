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


def test_everyday_words_need_a_tool_beside_them():
    found = lambda text: set(nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text)))
    everyday = found("PG Diploma, Sem 5, Spring 2024. Please express your interest: compensation and our recruitment process.")
    assert not {"postgresql", "sem", "spring", "express", "compensation", "recruitment"} & everyday
    assert {"spring", "java"} <= found("Core Java, Spring, SQL") and "spring" in found("Spring Boot services")
    assert "express" in found("Built APIs with Express.js") and "express" in found("MongoDB, Express, React, Node.js")
    assert "sem" in found("SEO/SEM campaigns") and "recruitment" in found("End-to-end recruitment for IT roles")
    assert "less" in found("Styled with Less.js")


def test_related_skills_count_but_different_ones_do_not():
    match = nlp_pipeline.calculate_semantic_skill_match
    for wanted, has in (("github", "git"), ("ms excel", "excel"), ("asp.net", ".net"), ("deep learning", "machine learning")):
        r = match({wanted}, {has})
        assert r["matched_skills"] == [wanted] and r["skill_match_ratio"] == 1.0  # 0.85 of a skill, over the 80% rule
    for wanted, has in (("mechanical engineering", "civil engineering"), ("sap sd", "sap fi"), ("automation testing", "manual testing"),
                        ("b2b", "b2c")):
        assert match({wanted}, {has}) == {"skill_match_ratio": 0.0, "matched_skills": [], "missing_skills": [wanted]}
    assert match({"react native"}, {"react"}) == {"skill_match_ratio": 0.625, "matched_skills": [], "missing_skills": ["react native"]}


def test_job_level_comes_from_the_title():
    level = lambda cv, title, text: nlp_pipeline.match_resume_to_job(cv, text, ["python"], ["python"], title)["parts"]["level"]
    fresher, senior = "Asha Rao\nIntern at Acme", "Asha Rao\nSenior developer at Acme"
    report = "Build APIs. You report to the engineering manager and learn from senior engineers."
    assert level(fresher, "Junior Developer", report) == 5 and level(senior, "Junior Developer", report) == 0
    assert level(senior, "Python Developer", report) == 0  # the manager is someone else
    assert level(senior, "Python Developer", "We want a senior engineer.") == 5
    assert level(fresher, "Python Developer", "Freshers can apply.") == 5


def test_text_nobody_can_see_is_not_read(tmp_path):
    import pymupdf as fitz
    cv = "Ravi Kumar, shop assistant with 2 years in retail. Handled the till and stocked the shelves."
    ad, box = "Kubernetes Terraform Jenkins", fitz.Rect(50, 500, 540, 600)
    white, dark = (1, 1, 1), (0.1, 0.1, 0.3)

    def read(draw, rotation=0):
        doc = fitz.open()
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(50, 50, 540, 200), cv)
        draw(page)
        page.set_rotation(rotation)
        doc.save(tmp_path / "cv.pdf")
        text = nlp_pipeline.extract_text_from_pdf(str(tmp_path / "cv.pdf"))
        assert "shop assistant" in text
        return "Terraform" in text
    assert not read(lambda p: p.insert_textbox(box, ad, color=white))
    assert not read(lambda p: p.insert_textbox(box, ad, color=white), rotation=90)
    assert not read(lambda p: p.insert_textbox(box, ad, fontsize=1))
    assert not read(lambda p: p.insert_textbox(fitz.Rect(50, 50, 540, 200), ad, color=white))  # behind visible text
    assert not read(lambda p: p.insert_text((50, 2000), ad))  # off the page
    assert read(lambda p: (p.draw_rect(box, color=dark, fill=dark), p.insert_textbox(box, ad, color=white)))  # a dark side panel
    assert read(lambda p: p.insert_textbox(box, ad, fontsize=8, color=(0.7, 0.7, 0.7)))  # pale, but readable


def test_a_pdf_that_never_ends_gives_no_text(monkeypatch, tmp_path):
    import nlp
    import pymupdf as fitz
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), "x")
    doc.update_stream(page.get_contents()[0], b"BT /helv 9 Tf 50 700 Td (Python Docker SQL) Tj ET\n" * 400_000, compress=True)
    doc.save(tmp_path / "bomb.pdf", deflate=True)
    assert os.path.getsize(tmp_path / "bomb.pdf") < 100_000  # tiny on disk, 20 MB of drawing inside
    monkeypatch.setattr(nlp, "MAX_PDF_SECONDS", 1)
    assert nlp_pipeline.extract_text_from_pdf(str(tmp_path / "bomb.pdf")) == ""


def test_job_board_html_becomes_plain_text():
    from routes.live_jobs import clean_html
    assert clean_html("<p>R&amp;D &lt;5 years</p><br/>Zone &amp;#038; Co") == "R&D <5 years Zone & Co"
    assert clean_html("&lt;b&gt;Python&lt;/b&gt; jobs") == "Python jobs" and clean_html("") == ""


def test_huge_scanned_page_is_rendered_small(monkeypatch, tmp_path):
    import pymupdf as fitz
    from pdf_text import MAX_OCR_SIDE_PX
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


def test_names_and_everyday_uses_are_not_skills():
    found = lambda text: set(nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text)))
    # Real job posts and CV lines: the company, the idiom or the initials, then the skill itself.
    for skill, no, yes in (
        ("c", ["Presented to the C-suite of a Series C startup", "C Vijay Kumar, Chennai", "Java, C#, C++ and ASP.NET", "SQL, C.Net"],
              ["Languages: C, C++, Java", "Python, C", "C/C++ developer", "Redux, C and REST API design"]),
        ("spark", ["Phone screen, then a Spark Hire video"], ["Hadoop, Spark, Hive", "Apache Spark", "Python and Spark pipelines"]),
        ("apache", ["Apache Kafka and Apache Airflow"], ["Nginx, Apache", "Apache web server"]),
        ("shell", ["Customers such as Shell and DHL"], ["Shell scripting", "Python, shell or PowerShell"]),
        ("sketch", ["From first sketch to start line"], ["Figma, Sketch"]),
        ("onboarding", ["An assessment is part of our onboarding"], ["Employee onboarding", "Recruitment, onboarding"]),
        ("leadership", ["Work with our leadership team", "Thought leadership"], ["Leadership: led a team of five"]),
        ("excel", ["For designers who excel in a dynamic team", "To excel at this job"], ["Exported reports to Excel", "Advanced Excel"]),
        ("oracle", ["Oracle ERP support", "Partners like Oracle Red Bull Racing"], ["Oracle, MySQL", "Oracle database"]),
        ("llm", ["LL.B, LLM (Corporate Law)"], ["RAG and LLM apps", "LLM-based workflows", "Large language models"]),
        ("devops", ["Azure DevOps boards"], ["DevOps intern"]),
        ("cypress", ["Office in Cypress, CA"], ["Cypress and Jest tests"]),
        ("rest api", ["the rest of the team"], ["RESTful services", "REST APIs"]),
        ("data structures", ["data"], ["DSA in Java", "Data Structures & Algorithms"]),
    ):
        assert not [t for t in no if skill in found(t)] and not [t for t in yes if skill not in found(t)], skill


def test_scanned_pages_are_found_one_by_one(tmp_path):
    import pymupdf
    from pdf_text import main
    page = pymupdf.open()
    page.new_page().insert_text((50, 72), "scan")
    photo = page[0].get_pixmap(dpi=40).tobytes("png")
    def pdf(*pages):
        doc = pymupdf.open()
        for text, picture in pages:
            p = doc.new_page()
            if picture: p.insert_image(p.rect, stream=photo)
            p.insert_text((50, 800), text)
        path = tmp_path / "cv.pdf"
        doc.save(path)
        return main(str(path))
    stamp, cv = ("Scanned by CamScanner", True), ("Python developer who built Docker services on AWS with SQL.", False)
    assert len(pdf(stamp, stamp, stamp)["scans"]) == 2  # 63 characters in all, but each page is a picture (2 are read)
    mixed = pdf(cv, stamp)
    assert "Python developer" in mixed["text"] and len(mixed["scans"]) == 1
    assert pdf(cv, ("References on request", False))["scans"] == []  # a short page of real text
    assert len(pdf(("", False))["scans"]) == 1  # no text at all: letters drawn as shapes


def test_the_ocr_model_is_loaded_once(monkeypatch, tmp_path):
    import base64, io, time
    from concurrent.futures import ThreadPoolExecutor
    import nlp
    from PIL import Image
    png = io.BytesIO(); Image.new("RGB", (8, 8)).save(png, "PNG")
    loaded = []
    class Reader:
        def __init__(self, *a, **k): time.sleep(0.2); loaded.append(1)
        def readtext(self, *a, **k): return ["Python developer"]
    monkeypatch.setattr(nlp.easyocr, "Reader", Reader)
    monkeypatch.setattr(nlp_pipeline, "_ocr_reader", None)
    monkeypatch.setattr(nlp_pipeline, "read_pdf", lambda path: {"text": "stamp", "scans": [base64.b64encode(png.getvalue()).decode()]})
    with ThreadPoolExecutor(3) as pool:
        texts = list(pool.map(nlp_pipeline.extract_text_from_pdf, ["a", "b", "c"]))
    assert texts == ["stamp\nPython developer"] * 3 and len(loaded) == 1
