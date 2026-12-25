"""Run from backend/: `python -m pytest`.
Needs the model download, not a database: without MONGO_URI, Mongo points at a dead port so import does not hang."""
import os

os.environ.setdefault("MONGO_URI", "mongodb://localhost:1/?serverSelectionTimeoutMS=200")
os.environ.setdefault("MONGO_DB", "intellihire_test")
import core  # noqa: E402
from nlp import ALL_SKILLS, nlp_pipeline  # noqa: E402

RESUME = "Jane Doe\nSenior Backend Engineer\nExperience\nBuilt Python and Docker services on AWS."
JOB = "We are hiring a senior engineer with python, docker and aws experience."


def test_symbol_skills_are_found():
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Built tools in C++, C# and .NET with Node.js."))
    assert {"c++", "c#", ".net", "nodejs"} <= set(found)
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Scikit-learn, sk-learn, CI/CD, TCP IP"))
    assert {"scikit-learn", "ci/cd", "tcp/ip"} <= set(found)
    found = nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text("Rust, Kotlin, Scala, Java, Perl, PHP, Ruby, Redis, MongoDB, MySQL"))
    assert len(found) == 10 and found == sorted(found)  # the same order after every restart


def test_prerequisite_gives_credit_but_skill_stays_missing():
    r = nlp_pipeline.calculate_semantic_skill_match({"python", "django"}, {"python"})
    assert r["matched_skills"] == ["python"] and r["missing_skills"] == ["django"]
    assert r["skill_match_ratio"] == round(min(1.0, 1.5 / (2 * 0.8)), 4)  # half credit kept
    r = nlp_pipeline.calculate_semantic_skill_match(ALL_SKILLS, set())
    assert r["missing_skills"] == sorted(ALL_SKILLS)  # the tracker shows the first 8: the same 8 after every restart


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
    for wanted, has in (("github", "git"), ("google sheets", "excel"), ("asp.net", ".net"), ("deep learning", "machine learning")):
        r = match({wanted}, {has})
        assert r["matched_skills"] == [wanted] and r["skill_match_ratio"] == 1.0  # 0.85 of a skill, over the 80% rule
    for wanted, has in (("mechanical engineering", "civil engineering"), ("sap sd", "sap fi"), ("automation testing", "manual testing"),
                        ("b2b", "b2c")):
        assert match({wanted}, {has}) == {"skill_match_ratio": 0.0, "matched_skills": [], "missing_skills": [wanted]}
    # one way only: who has MongoDB has NoSQL, not the other way round
    assert match({"nosql"}, {"mongodb"})["skill_match_ratio"] == 1.0 and match({"mongodb"}, {"nosql"})["matched_skills"] == []
    assert match({"react native"}, {"react"}) == {"skill_match_ratio": 0.625, "matched_skills": [], "missing_skills": ["react native"]}


def test_job_level_comes_from_the_title():
    level = lambda cv, title, text: nlp_pipeline.match_resume_to_job(cv, text, ["python"], ["python"], title)["parts"]["level"]
    fresher, senior = "Asha Rao\nIntern at Acme", "Asha Rao\nSenior developer at Acme"
    report = "Build APIs. You report to the engineering manager and learn from senior engineers."
    assert level(fresher, "Junior Developer", report) == 5 and level(senior, "Junior Developer", report) == 0
    assert level(senior, "Python Developer", report) == 0  # the manager is someone else
    assert level(senior, "Python Developer", "We want a senior engineer.") == 5
    assert level(fresher, "Python Developer", "Freshers can apply.") == 5
    assert level(fresher, "Product Manager Intern", report) == 5 and level(senior, "Lead Generation Executive", report) == 0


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
    assert is_fresher_role("Developer, 0 - 3 years") and is_fresher_role("Product Manager Intern")
    assert is_fresher_role("Lead Generation Executive") and is_fresher_role("Staff Nurse")
    assert not is_fresher_role("Data Analyst 3-5 yr") and not is_fresher_role("Software Engineer III") and not is_fresher_role("")


def test_salaries_say_what_they_are():
    from routes.live_jobs import salary_range
    assert salary_range(50000, 60000, "EUR", "yearly") == "EUR 50000 - 60000 a year"
    assert salary_range(40, 40, "USD", "Hourly") == "USD 40 an hour" and salary_range(None, None, "USD", "yearly") == ""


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
    assert nlp_pipeline.match_resume_to_job("Asha\nHR executive", jd, [], ["python"], "HR Manager")["parts"]["title"] == 8


def test_missing_skills_rule_out_a_perfect_score():
    skills = ["python", "docker", "aws", "sql", "git"]
    r = nlp_pipeline.match_resume_to_job(RESUME, JOB, skills[:4], skills, "Senior Backend Engineer")
    assert r["missing_skills"] == ["git"] and r["similarity_score"] <= 95


def test_password_hash_round_trip():
    stored = core.hash_password("hunter22")
    assert core.verify_password("hunter22", stored)
    assert not core.verify_password("hunter23", stored) and not core.weak_hash(stored)
    # "hunter22" as the version before 2026-12-25 stored it, without its setting
    old = ("ce3f7d027bed5bc01e67daf4667b864f$"
           "195127dc370c6923c64a44a116460fa3a857eae983c7f3ad959b3f1b5b8d6990"
           "3e4cc0dcbb3c9a50b64bdcb12838b29c7f1e9108cec481b90c129986cf3fff76")
    assert core.weak_hash(old) and core.verify_password("hunter22", old) and not core.verify_password("hunter23", old)


def test_token_round_trip_and_tamper():
    token = core.make_token("64b000000000000000000001")
    assert core.read_token(token) == "64b000000000000000000001"
    user_part, rest = token.split(".", 1)
    assert core.read_token("64b000000000000000000002." + rest) is None
    assert core.read_token(token[:-1] + ("0" if token[-1] != "0" else "1")) is None
    assert core.read_token("") is None


def test_having_none_of_the_skills_cuts_the_score_only_when_the_job_names_several():
    score = lambda *job: nlp_pipeline.match_resume_to_job("Asha drafts petitions and appears in court.", "Advocate for court matters.", ["teaching"], list(job))
    one, several = score("litigation"), score("litigation", "legal research", "legal drafting")
    assert one["skill_match_ratio"] == several["skill_match_ratio"] == 0
    assert abs(several["similarity_score"] - 0.3 * one["similarity_score"]) < 0.02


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


def test_common_spellings_lists_and_negations():
    found = lambda text: set(nlp_pipeline.resume_skills(text))
    assert {"html", "css", "javascript", "power bi", "gcp", "aws", "nlp", "ci/cd"} <= found(
        "CV\nHTML5, CSS3, ES6, PowerBI, Google Cloud Platform, Amazon Web Services, Natural Language Processing, CICD")
    assert {"staad pro", "data pipeline", "excel", "tally", "gst"} <= found("CV\nSTAAD.Pro, data pipelines, Microsoft Excel, Tally and GST")
    assert {"go", "rust"} <= found("CV\nGo, Python, Rust") and "r" in found("CV\nPython, R, SQL")
    assert "go" not in found("CV\nThe go-to person for Python") and "r" not in found("CV\nR&D team, SQL reports")
    # names, addresses and everyday words are not skills
    for text, no in (("Karthik C\nPython developer", "c"), ("Ruby Kumari\nHR executive", "ruby"), ("Asha\nCourier at Blue Dart", "dart"),
                     ("P Singh\npy.singh@mail.com", "python"), ("Asha\nSwift response to customers", "swift"),
                     ("Asha\nRan a multi-node cluster", "nodejs"), ("Asha\nLymph node dissection", "nodejs"), ("Asha\nTF-IDF search", "tensorflow"),
                     ("Asha\nUsed version control systems", "control systems"), ("Asha\nSkills\nPython\nHobbies\nCooking, Photography", "cooking"), ("Asha\nWashed the conical flask", "flask")):
        assert no not in found(text), text
    assert {"ruby", "swift", "flask", "nodejs", "react"} <= found("CV\nRuby on Rails, Swift for iOS, Flask, Node, used React to build pages")
    # an item of the Skills section is a skill, also when the word is ambiguous elsewhere
    assert {"go", "oracle", "recruitment", "e-commerce", "c"} <= found("Asha\nSKILLS\nLanguages: Go | C\nOracle (basic), Recruitment, eCommerce")
    assert not {"oracle", "recruitment"} & found("Asha\nEXPERIENCE\nOracle, the recruitment partner")
    # every other spelling must lead to a skill; these three mean one only in a longer name or in the Skills section
    from nlp import ALIAS_MAP
    assert {a for a in ALIAS_MAP if not found(f"CV\nWorked with {a} daily")} == {"ecommerce", "elearning", "counselling"}
    assert {"d3.js", "three.js"} <= found("CV\nCharts in D3.js and Three.js") and "javascript" not in found("CV\nD3.js")
    assert {"aws", "cloudformation"} <= found("CV\nAWS CloudFormation")
    assert found("CV\nNo experience in Java or Kotlin. Strong Python.") == {"python"}
    assert "kubernetes" not in found("Dev\nKubernetes is not required. Docker is.")


def test_technical_skills_decide_and_a_framework_shows_its_language():
    m = nlp_pipeline.match_resume_to_job
    cook, teacher = "Cook with good communication and teamwork.", "Mathematics teacher. Taught algebra to classes of forty pupils."
    ad = "We need a mathematics teacher with good communication to teach algebra to pupils."
    skills = nlp_pipeline.extract_skills(ad)
    score = lambda cv: m(cv, ad, nlp_pipeline.extract_skills(cv.lower()), skills, "Mathematics Teacher")["similarity_score"]
    assert set(skills) == {"communication", "teaching"} and score(teacher) > score(cook) + 20
    r = m("Call centre agent, communication.", "Java developer with communication", ["communication"], ["java", "communication"])
    assert r["skill_match_ratio"] == 0 and r["similarity_score"] < 20 and r["matched_skills"] == ["communication"]
    assert m(ad, ad, [], [])["similarity_score"] > 95  # no skill we know: the texts alone decide
    assert nlp_pipeline.calculate_semantic_skill_match({"python"}, {"django"})["matched_skills"] == ["python"]
    both = lambda must: nlp_pipeline.calculate_semantic_skill_match({"python", "docker"}, {"python"}, must)["skill_match_ratio"]
    assert both(("docker",)) < both(()) < both(("python",))
    assert nlp_pipeline.get_skill_recommendations(["accounting", "gst"])[0] == "excel"  # not Python for an accountant
    assert nlp_pipeline.get_skill_recommendations(["communication"]) == [] and "python" in nlp_pipeline.get_skill_recommendations([])


def test_new_fields_are_known_and_company_talk_is_not():
    found = lambda text: set(nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text)))
    for text, skills in (
        ("Staff nurse: patient care, vital signs and infection control in the ICU", {"nursing", "patient care", "vital signs", "infection control"}),
        ("School teacher, lesson plans and classroom management", {"teaching", "lesson planning", "classroom management"}),
        ("General ledger, journal entries, bank reconciliation, month-end close", {"general ledger", "journal entries", "reconciliation", "month end close"}),
        ("MS Office, VLOOKUP and pivot tables", {"ms office", "excel"}), ("UI/UX designer: user research, wireframing", {"ui design", "ux design", "wireframing"}),
        ("PLC programming and SCADA", {"plc", "scada"}), ("Chef, Puppet and Ansible", {"chef", "puppet", "ansible"}),
        ("Sous chef: menu planning, food safety", {"cooking", "menu planning", "food safety"}), ("Laravel, Spring Boot, Maven, Jenkins", {"laravel", "spring", "maven"}),
        ("RAG and LLM pipelines; Airflow, dbt, Snowflake", {"rag", "llm", "dbt", "snowflake"}), ("Civil litigation, legal research", {"litigation", "legal research"}),
        ("GD&T, soldering and JSON web tokens", {"gd&t", "soldering", "jwt"}), ("Customer support executive, Zendesk", {"customer service", "zendesk"}),
        ("IT support and help desk; internet of things; anti-money laundering", {"technical support", "iot", "aml"}),
        ("Programmable logic controllers, computational fluid dynamics", {"plc", "cfd"}),
        ("B.Tech in Mechanical Engineering. Statistics, SQL", {"mechanical engineering", "statistics"}),
    ):
        assert skills <= found(text), (text, skills - found(text))
    # real job ads: the company, the perks, the legal notice, the team next door
    for text, no in (
        ("Our head chef cooks lunch for the office", "chef"), ("a $1 billion valuation", "valuation"), ("Barclays PLC", "plc"),
        ("a sea-front office in Goa", "front office"), ("free tutoring, counseling and financial planning", "tutoring"),
        ("free tutoring, counseling and financial planning", "financial planning"), ("a degree in nursing or a related field", "nursing"),
        ("read our GDPR notice", "gdpr"), ("Built a Hotel Management System in Java", "hotel management"), ("a leader in logistics", "logistics"),
        ("make the most of your workday", "workday"), ("a marketing maven", "maven"), ("you work with product management", "product management"),
        ("ICH-GCP guidelines", "gcp"), ("CAD 80,000 a year", "cad"), ("Objective: C++ developer", "objective-c"), ("Ajax Systems makes alarms", "ajax"),
        ("Bachelor's degree in computer science, statistics, or a related field", "statistics"), ("JSON web tokens", "json"),
        ("security information and event management", "event management"), ("end patient care one hour early", "patient care"),
    ):
        assert no not in found(text), (text, no)


def test_weights_are_learned_from_choices_within_one_job():
    import numpy as np
    from scripts.learn_weights import in_order, learn, tried_on_others
    rng = np.random.default_rng(0)
    X, job = rng.uniform(0, 50, (400, 2)), np.repeat(np.arange(40), 10)
    strict = np.repeat(rng.uniform(-10, 10, 40), 10)  # some recruiters say yes far more easily than others
    y = (X @ [0.2, 1.0] + strict + rng.normal(0, 3, 400) > 30).astype(int)
    w = learn(X, y, job, [1, 1])
    assert 0.1 < w[0] / w[1] < 0.5  # from equal weights most of the way to the 0.2 above
    assert (learn(X, 1 - y, job, [1, 1]) >= 0).all()  # a better match never lowers a score
    assert in_order(X, y, job, w) > in_order(X, y, job, np.ones(2)) + 0.05
    learned, now = tried_on_others(X, y, job, np.ones(2))
    assert learned > now


def test_years_of_experience():
    from datetime import datetime
    from nlp import RESUME_LEVELS, level_of, years_asked, years_worked
    asked = lambda text, field="": years_asked(field, text)
    assert asked("", "0-2 years") == 0 and asked("5 years of experience", "2+ yrs") == 2 and asked("", "Fresher") is None
    assert asked("3+ years of backend experience, 1+ year of experience with Docker") == 3
    assert asked("Our company has 12 years of experience. Bonds run 5 years.") is None

    now = datetime(2026, 12, 1)
    has = lambda experience, text="": years_worked(experience, text, now)
    assert has("Acme, Jan 2020 - Dec 2021\nBeta, 06/2021 to 06/2022") == 2.5  # the overlap counts once
    assert has("Acme 2022 - Present") == 5.0 and has("Acme, Jan 2025 – Jun 2025") == 0.5
    assert has("Novartis 2018 - 2021\nSeptember 2021 - Dec 2021") == 3.3  # Novartis is not November
    assert has("", "Backend developer with 4 years of hands-on Python experience") == 4 and has("Built APIs") is None
    cv = "Asha\nEducation\nB.Tech, 2016 - 2020\nExperience\nAcme, Jan 2024 - Dec 2024\nPython services"
    r = nlp_pipeline.match_resume_to_job(cv, "Python developer", ["python"], ["python"], "Developer", experience="3+ years")
    assert r["years"] == {"asked": 3, "has": 1.0} and r["parts"]["years"] == -10  # studying is not work
    assert nlp_pipeline.match_resume_to_job("Asha\nPython", "Python developer", ["python"], ["python"], experience="3+ years")["parts"]["years"] == 0

    level = lambda text: level_of(text, RESUME_LEVELS)
    assert level("Team Lead, college fest") is None and level("Senior Backend Engineer at Acme") == "senior"
    assert level("Internship at Acme") == "junior" and level("Data entry work") is None


def test_sections_of_a_cv():
    s = nlp_pipeline.extract_sections("Asha\nAcademic Projects\nChat app\nProfessional Skills\nPython\nWork Experience\nAcme")
    assert "Chat app" in s["projects"] and "Python" in s["skills"] and "Acme" in s["experience"]
    # company names and job titles are not headings: the dates below them are work
    work = lambda *lines: nlp_pipeline.extract_sections("Asha\nWork Experience\n" + "\n".join(lines) + "\nJan 2018 - Dec 2023")["experience"]
    for line in ("HCL Technologies", "Technical Lead", "Lab Engineer, Pune University", "Profile Software", "Technologies: Java, Spring",
                 "Education Consultant", "Trained MBA interns"):
        assert "2018" in work(line), line
    for line in ("Education", "Education: Delhi", "Educational Qualification", "Tools & Technologies", "Technical Proficiency", "B.Tech, IIT Delhi",
                 "Delhi University - B.Com (Hons)", "Bachelor of Technology in Computer Science, Anna University, Chennai"):
        assert "2018" not in work(line), line


def test_the_model_reads_every_word():
    """It silently drops what is past its limit, and at 200 words a piece that was a fifth of a CV."""
    text = " ".join(f"Kubernetes/PostgreSQL v{i}" for i in range(105))
    pieces = nlp_pipeline.chunks(text)
    assert " ".join(pieces) == text and nlp_pipeline.chunks("") == [""]
    assert [len(p.split()) for p in pieces] == [70, 70, 70]  # not 100, 100 and a last one of 10 that counts as much


def test_one_endless_word_does_not_stall_the_server():
    import time
    from nlp import NEGATED
    start = time.perf_counter()
    for text in ("a" * 50_000, "a and " * 8_000):
        NEGATED.sub(" ", nlp_pipeline.preprocess_text(text))
    assert time.perf_counter() - start < 1  # it was over 30 seconds, with every other request waiting


def test_fi_and_fl_from_latex_are_two_letters(tmp_path):
    import pymupdf
    from pdf_text import main
    doc = pymupdf.open()
    doc.new_page().insert_htmlbox((50, 50, 500, 200), "<p>Air\ufb02ow, Snow\ufb02ake and Tensor\ufb02ow in many \ufb01les of code at work</p>")
    doc.save(tmp_path / "cv.pdf")
    assert "Airflow, Snowflake and Tensorflow" in " ".join(main(str(tmp_path / "cv.pdf"))["text"].split())
