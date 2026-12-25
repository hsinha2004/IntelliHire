"""Resume parsing, skill extraction and resume-to-job matching."""
import base64
import io
import json
import math
import os
import re
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import easyocr
import numpy as np
from fastapi import HTTPException
from PIL import Image
from sentence_transformers import SentenceTransformer, util

from core import UPLOAD_DIR, Counted

PDF_READER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pdf_text.py")
MAX_PDF_SECONDS = 20  # an ordinary CV takes about one, a file built to be slow never ends
_pdf_slots = threading.BoundedSemaphore(2)  # each may use pdf_text.MEMORY_LIMIT_BYTES
_ocr_lock = threading.Lock()  # one page needs about as much memory as the server has
# Each CV waiting to be read holds one of the API's 40 threads, and every request needs one: past this many waiting,
# uploads are turned away, so a burst of PDFs (slow ones on purpose, or scans) cannot stall the whole site.
MAX_PDF_QUEUE = 20
MAX_PDF_WAIT = 30  # seconds in that line; ordinary CVs ahead take about one each
MAX_OCR_QUEUE = 3
_pdf_queue = threading.BoundedSemaphore(MAX_PDF_QUEUE)
_ocr_queue = threading.BoundedSemaphore(MAX_OCR_QUEUE)
KEPT_TEXT_CHARS = 10_000  # of a CV's text stored with it; its skills are found in all of the text


class ReaderBusy(Exception):
    """Too many CVs are already waiting to be read."""

# ============== SKILL DATABASE ==============

# Load Skills Configuration
with open("skills_config.json", "r") as f:
    config = json.load(f)

TECH_SKILLS = set(config["TECH_SKILLS"])
SOFT_SKILLS = set(config["SOFT_SKILLS"])
ALL_SKILLS = TECH_SKILLS.union(SOFT_SKILLS)
ALIAS_MAP = config.get("ALIAS_MAP", {})
DOMAIN_SKILLS = config.get("DOMAIN_SKILLS", {})
SKILL_DEPENDENCIES = config.get("SKILL_DEPENDENCIES", {})
SEMANTIC_SKILL_GROUPS = [set(g) for g in config.get("SEMANTIC_SKILL_GROUPS", [])]
IMPLIED_LANGUAGES = config.get("IMPLIED_LANGUAGES", {})  # who writes Django writes Python
# longest first, so "node.js" is read before "js"
ALIASES = [(re.compile(r'(?<![a-zA-Z0-9])' + r"[\s-]+".join(map(re.escape, alias.split())) + r'(?![a-zA-Z0-9])', re.IGNORECASE), target,
            re.search(r"[a-z0-9]+", alias)[0])  # its first word: a text without it cannot use this spelling
           for alias, target in sorted(ALIAS_MAP.items(), key=lambda x: len(x[0]), reverse=True)]

# ============== NLP PIPELINE ==============

def beside(skill: str, *words: str) -> List[str]:
    """The skill next to a related word, as in a list of tools: "spark hadoop", "hadoop and spark"."""
    return [form for w in words for a, b in ((skill, w), (w, skill)) for form in (f"{a} {b}", f"{a} and {b}", f"{a} or {b}")]


# Skills whose name is also an everyday word ("go to market", "R&D", "spend less time") or a company ("Adobe India
# Hackathon") count only when written unambiguously. After changing these, run scripts/recheck_skill.py on the server.
# Plain spellings and job names of a skill are in SKILL_FORMS in skills_config.json; the ones here need a word beside them.
UNAMBIGUOUS_FORMS = {**config["SKILL_FORMS"],
                     "go": ["golang", "go lang", "go language", "go programming"]
                           + beside("go", "python", "java", "rust", "c++", "c#", "javascript", "typescript", "ruby", "kotlin", "scala",
                                    "php", "nodejs", "node", "sql", "grpc", "docker", "kubernetes", "postgresql"),
                     "r": ["r programming", "r language", "rstudio", "r studio"]
                          + beside("r", "python", "sql", "sas", "spss", "stata", "matlab", "julia", "tableau", "power bi", "pandas",
                                   "statistics", "scala"),
                     # also a first name ("Ruby Kumari"), an adjective ("swift response") and "the numbers tally"
                     "ruby": ["ruby on rails", "ruby programming", "ruby language", "ruby developer", "using ruby", "in ruby"]
                             + beside("ruby", "rails", "python", "java", "javascript", "typescript", "php", "perl", "go", "rust", "scala",
                                      "elixir", "nodejs", "node", "c++", "c#", "sql", "postgresql", "html"),
                     "swift": ["swiftui", "swift ui", "swift programming", "swift language", "swift developer", "using swift", "in swift", "swift for"]
                              + beside("swift", "ios", "xcode", "objective c", "uikit", "kotlin", "java", "python", "javascript",
                                       "typescript", "flutter", "react native", "android", "c++", "c#", "go", "rust"),
                     "tally": ["tally erp", "tally prime", "tallyprime", "tally software", "in tally", "using tally", "on tally", "of tally"]
                              + beside("tally", "gst", "tds", "excel", "ms office", "quickbooks", "sap", "zoho", "accounting",
                                       "accounts", "bookkeeping", "payroll", "taxation", "busy"),
                     "less": ["less css", "lesscss"],  # 1 in 11 job posts said "less" as a word, never the tool
                     # "Spring 2024", "please express your interest", "Sem 5": counted only by full name or beside a related tool
                     "spring": ["spring boot", "springboot", "java spring", "spring java", "spring hibernate", "hibernate spring"]
                               + [f"spring {p}" for p in ("framework", "mvc", "cloud", "security", "data jpa", "batch", "webflux")],
                     "express": ["expressjs", "nodejs express", "express nodejs", "node express", "express node", "react express", "express react",
                                 "mongodb express", "express mongodb", "express framework"],
                     # a node is also a server, a point in a graph and a chip size
                     "nodejs": ["nodejs", "node developer", "node backend", "node api", "node apis"]
                               + beside("node", "express", "expressjs", "react", "angular", "vue", "nextjs", "javascript", "typescript", "mongodb",
                                        "python", "java", "php", "flask", "django", "html", "css", "sql", "mysql", "postgresql", "npm"),
                     "sem": ["search engine marketing", "seo sem", "sem seo", "seo and sem", "sem and seo", "sem campaigns",
                             "sem ppc", "ppc sem"],
                     # "our recruitment process" is in ads for any job
                     "recruitment": [f"{p} recruitment" for p in ("end to end", "full cycle", "technical", "it", "bulk", "campus",
                                                                  "volume", "talent")]
                                    + [f"recruitment {p}" for p in ("lifecycle", "life cycle", "and selection", "strategy",
                                                                    "management", "specialist", "executive", "coordinator")],
                     "adobe": [f"adobe {p}" for p in ("photoshop", "illustrator", "indesign", "xd", "premiere", "after effects",
                                                      "lightroom", "audition", "animate", "acrobat", "creative suite",
                                                      "creative cloud", "analytics", "experience manager", "aem", "firefly")],
                     # "C-suite", "Series C", and initials in a name: "C Vijay Kumar"
                     "c": beside("c", "c++", "java", "python", "javascript", "html", "css", "sql", "mysql", "php", "matlab", "assembly",
                                 "verilog", "vhdl", "rust", "linux", "unix", "arduino", "dbms", "kotlin", "fortran", "rest api",
                                 "graphql", "redux", "react", "data structures", "programming", "language", "languages", "embedded"),
                     # the companies Spark Hire and Spark Advisors
                     "spark": ["apache spark", "pyspark", "spark streaming", "spark structured streaming", "spark core", "spark ml",
                               "spark mllib", "spark jobs", "spark clusters", "spark dataframes"]
                              + beside("spark", "hadoop", "hdfs", "hive", "kafka", "flink", "airflow", "databricks", "scala", "python",
                                       "java", "sql", "aws", "emr", "glue", "snowflake", "etl", "dbt", "big data", "pandas"),
                     # the web server, not Apache Kafka or Apache Airflow, which are skills of their own
                     "apache": ["apache server", "apache http", "apache httpd", "apache2", "apache web server"]
                               + beside("apache", "nginx", "tomcat", "mysql", "linux", "php", "iis"),
                     "shell": ["shell scripting", "shell script", "shell scripts", "shell programming"]
                              + beside("shell", "bash", "python", "perl", "powershell", "linux", "unix", "awk"),
                     "sketch": ["sketch app"] + beside("sketch", "figma", "adobe xd", "xd", "invision", "zeplin", "photoshop",
                                                       "illustrator", "framer", "axure", "canva"),
                     # "our onboarding process" is in ads for any job
                     "onboarding": ["new hire onboarding", "onboarding specialist", "onboarding program", "onboarding programs"]
                                   + beside("onboarding", "employee", "offboarding", "recruitment", "recruiting", "induction", "payroll",
                                            "hris", "talent acquisition", "performance management", "employee engagement"),
                     # the database, not Oracle ERP, NetSuite or the employer
                     "oracle": ["oracle database", "oracle databases", "oracle db", "oracle dba", "oracle 11g", "oracle 12c", "oracle 19c"]
                               + beside("oracle", "sql", "pl/sql", "sql server", "mysql", "postgresql", "mongodb", "db2", "java"),
                     # LLM is also a law degree
                     "llm": ["llms", "large language model", "large language models"]
                            + [f"llm {w}" for w in ("based", "driven", "powered", "evaluation", "developer", "engineer", "agents",
                                                    "applications", "apps", "api", "apis", "integration", "fine tuning", "models",
                                                    "workflows", "pipelines", "inference")]
                            + beside("llm", "ai", "genai", "generative ai", "rag", "langchain", "openai", "nlp", "python",
                                     "machine learning", "deep learning", "prompt engineering"),
                     # other ways to write the same skill
                     "rest api": ["rest api", "rest apis", "restful", "rest services", "rest web services", "rest endpoints"],
                     "microservices": ["microservices", "microservice", "micro services"],
                     "websockets": ["websockets", "websocket", "web sockets"], "material ui": ["material ui", "mui"],
                     "generative ai": ["generative ai", "gen ai", "genai"], "oop": ["oop", "oops", "object oriented"],
                     "data structures": ["data structures", "data structure", "dsa"], "algorithms": ["algorithms", "dsa"],
                     # Found in 2,000 real job ads as something else: "our head chef", "your workday", "Barclays PLC", "$1 billion valuation"
                     "chef": ["chef cookbooks", "chef infra"] + beside("chef", "puppet", "ansible", "terraform", "jenkins", "saltstack"),
                     "puppet": ["puppet enterprise"] + beside("puppet", "chef", "ansible", "terraform", "jenkins", "saltstack"),
                     "helm": ["helm charts", "helm chart"]
                             + beside("helm", "kubernetes", "terraform", "argocd", "argo cd", "docker", "istio", "ansible", "kustomize"),
                     "maven": ["apache maven"] + beside("maven", "gradle", "jenkins", "ant", "java", "spring", "git", "junit", "selenium",
                                                        "hibernate", "svn", "jira", "nexus"),
                     "unity": ["unity3d", "unity 3d", "unity engine", "unity developer", "unity game"]
                              + beside("unity", "unreal", "unreal engine", "c#", "blender", "game development"),
                     "julia": ["julia programming", "julia language"] + beside("julia", "python", "r", "matlab", "fortran"),
                     "elixir": ["elixir developer", "elixir programming"]
                               + beside("elixir", "erlang", "phoenix", "ruby", "go", "scala", "python", "rust"),
                     "objective-c": beside("objective c", "swift", "ios", "xcode", "uikit", "cocoa", "java", "kotlin"),  # "Objective: C++ developer"
                     "blender": ["blender 3d"] + beside("blender", "maya", "3ds max", "cinema 4d", "zbrush", "unity", "unreal engine",
                                                        "after effects", "autocad", "houdini", "3d modeling", "sketchup"),
                     "maya": ["autodesk maya"] + beside("maya", "blender", "3ds max", "cinema 4d", "zbrush", "houdini"),
                     "creo": ["ptc creo", "creo parametric"] + beside("creo", "solidworks", "catia", "autocad", "ansys", "nx"),
                     "sas": ["base sas", "sas programming", "sas programmer", "sas enterprise", "sas macros", "sas studio", "sas viya"]
                            + beside("sas", "r", "python", "spss", "stata", "sql", "matlab", "excel", "tableau"),
                     # DBT is also a therapy, DAX a share index
                     "dbt": ["dbt core", "dbt cloud", "dbt models", "data build tool"]
                            + beside("dbt", "snowflake", "sql", "airflow", "bigquery", "redshift", "databricks", "looker", "fivetran", "spark", "python"),
                     "dax": [f"dax {w}" for w in ("queries", "measures", "functions", "formulas", "expressions")]
                            + beside("dax", "power bi", "power query", "excel", "sql", "ssas"),
                     "rag": ["retrieval augmented generation"]
                            + [f"rag {w}" for w in ("pipeline", "pipelines", "system", "systems", "based", "application", "applications", "chatbot",
                                                    "architecture", "architectures")]
                            + beside("rag", "llm", "llms", "langchain", "genai", "generative ai", "ai agents", "vector databases",
                                     "prompt engineering", "embeddings", "fine tuning"),
                     # in 1 of 14 ads, mostly about the company's product
                     "ai agents": ["agentic workflows", "agentic systems", "multi agent systems", "ai agent development"]
                                  + [f"{w} ai agents" for w in ("build", "building", "built", "design", "designing", "develop", "developing", "deploying")]
                                  + beside("ai agents", "llm", "llms", "rag", "langchain", "mcp"),
                     "iot": ["internet of things", "iot based", "iot project", "iot projects", "iot development", "iot engineer", "iot applications"]
                            + beside("iot", "arduino", "raspberry pi", "embedded systems", "mqtt", "esp32", "nodemcu", "sensors", "robotics", "python"),
                     "workday": [f"workday {w}" for w in ("hcm", "hris", "financials", "payroll", "recruiting", "reporting", "studio", "integrations")]
                                + beside("workday", "sap", "netsuite", "successfactors", "peoplesoft", "oracle hcm", "adp", "hris"),
                     "plc": ["plc programming", "plc programmer", "plc logic", "plcs", "plc based", "plc panel", "plc control", "siemens plc",
                             "allen bradley", "ladder logic", "programmable logic controller", "programmable logic controllers"]
                            + beside("plc", "scada", "hmi", "vfd", "drives", "automation", "robotics", "dcs"),
                     "cfd": ["computational fluid dynamics", "cfd analysis", "cfd simulation", "cfd simulations", "cfd modeling", "cfd software", "cfd tools"]  # also a kind of trade
                            + beside("cfd", "ansys", "fluent", "openfoam", "fea", "finite element analysis", "simulation", "thermal", "aerodynamics", "solidworks"),
                     "mcp": ["mcp server", "mcp servers", "model context protocol"] + beside("mcp", "llm", "rag", "langchain", "langgraph", "ai agents"),
                     "prisma": ["prisma orm"] + beside("prisma", "postgresql", "mysql", "mongodb", "nodejs", "nextjs", "express", "expressjs", "typescript", "graphql", "sequelize"),
                     "cad": [f"cad {w}" for w in ("design", "drawings", "drafting", "software", "modeling", "modelling", "cam", "tools")]
                            + ["2d cad", "3d cad", "computer aided design"],  # "CAD 80,000" is Canadian dollars
                     "typing": ["typing speed", "touch typing", "fast typing", "english typing", "hindi typing", "typing skills", "typing test", "wpm"],
                     "translation": ["translator"] + [f"{p} translation" for p in ("language", "document", "legal", "medical", "technical")]
                                    + ["translation services", "translation projects"]
                                    + beside("translation", "localization", "interpretation", "proofreading", "transcription"),
                     "valuation": ["business valuation", "company valuation", "equity valuation", "valuation models", "valuation modeling",
                                   "valuation analysis", "valuation techniques", "dcf", "discounted cash flow"],
                     "underwriting": ["underwriter", "underwriting experience", "underwriting guidelines", "underwriting process", "underwriting decisions"]
                                     + [f"{p} underwriting" for p in ("credit", "loan", "insurance", "mortgage", "risk", "in")],
                     # a staff benefit ("help with anxiety, financial planning and legal issues"), a tool that checks applicants, an industry
                     "financial planning": ["financial planning and analysis", "financial planning analysis", "fp a", "in financial planning",
                                            "financial planning and reporting", "financial planning and budgeting"],
                     "fraud detection": ["fraud analysis", "fraud analyst", "fraud investigation", "fraud investigations"]
                                        + [f"fraud detection {w}" for w in ("models", "systems", "analytics", "rules", "algorithms", "experience")],
                     "e-commerce": [f"e-commerce {w}" for w in ("operations", "management", "manager", "executive", "listings", "catalog", "marketplaces",
                                                                "specialist", "development", "website", "websites")] + ["amazon seller central"],
                     # a department in most company descriptions
                     "procurement": [f"procurement {w}" for w in ("specialist", "manager", "executive", "officer", "engineer", "planning", "process",
                                                                  "processes", "operations", "management", "strategy", "experience")]
                                    + ["strategic sourcing", "purchase executive", "purchase officer", "purchase manager"]
                                    + beside("procurement", "sourcing", "purchasing", "vendor management", "supplier management", "inventory management"),
                     "technical support": [f"technical support {w}" for w in ("engineer", "specialist", "representative", "executive", "experience",
                                                                              "associate", "analyst")]
                                          + ["in technical support", "tech support", "it support", "desktop support", "help desk", "helpdesk"],
                     "quality control": [f"{a} {w}" for a in ("quality control", "qc") for w in ("inspector", "inspection", "inspections", "engineer",
                                         "officer", "analyst", "executive", "chemist", "technician", "manager", "checks", "tests", "testing", "procedures")]
                                        + beside("quality control", "quality assurance", "quality inspection", "six sigma", "gmp", "iso 9001",
                                                 "production", "manufacturing"),
                     # "turn wireframes into code" is a developer's job, "an interest in photography" nobody's
                     "wireframing": ["wireframing", "create wireframes", "creating wireframes", "wireframes and prototypes"],
                     "photography": ["photographer"] + [f"{p} photography" for p in ("product", "event", "wedding", "portrait", "fashion", "food")]
                                    + beside("photography", "videography", "photo editing", "video editing", "lightroom", "photoshop", "cinematography"),
                     "animation": ["2d animation", "3d animation", "2d and 3d animation", "character animation", "animator"]
                                  + beside("animation", "motion graphics", "after effects", "illustration", "blender", "vfx"),
                     # "a degree in nursing or a related field", "pregnancy or nursing", "teaching others"
                     "nursing": ["registered nurse", "staff nurse", "icu nurse", "head nurse", "nurse at", "as a nurse", "b.sc nursing", "bsc nursing",
                                 "gnm"] + [f"nursing {w}" for w in ("care", "officer", "experience", "procedures", "duties", "assistant", "staff")],
                     "teaching": ["teaching experience", "teaching assistant", "classroom teaching", "online teaching", "school teacher",
                                  "primary teacher", "teacher at", "as a teacher", "b.ed", "pgt", "tgt"]
                                 + [f"teaching {w}" for w in ("methods", "methodologies", "techniques", "skills")]
                                 + [form for t in ("mathematics", "maths", "math", "science", "english", "hindi", "physics", "chemistry", "biology",
                                                   "computer science") for form in (f"teaching {t}", f"taught {t}", f"{t} teacher")],
                     "pharmacy": ["pharmacist", "pharmacy technician", "pharmacy assistant", "pharmacy operations", "hospital pharmacy",
                                  "retail pharmacy", "community pharmacy", "b.pharm", "d.pharm", "m.pharm", "dispensing medicines", "dispensing medication"],
                     "cooking": ["line cook", "commis chef", "sous chef", "chef de partie", "head chef", "executive chef", "indian cuisine",
                                 "continental cuisine", "chinese cuisine", "cooking skills", "cooking techniques"],
                     "baking": ["pastry", "baker", "bakery", "cake making", "cake decorating", "bread making"],
                     "front office": ["front desk", "receptionist"]
                                     + [f"front office {w}" for w in ("executive", "operations", "manager", "associate", "assistant")],
                     "e-learning": ["articulate storyline", "articulate 360", "scorm"]
                                   + [f"e-learning {w}" for w in ("development", "content", "modules", "module", "courses", "developer")],
                     "molecular biology": ["molecular biology techniques"]
                                          + beside("molecular biology", "pcr", "cell culture", "western blot", "microbiology")}
# Not the skill when this word comes right before (first list) or after (second list) it.
NOT_BESIDE = {"leadership": ("our senior executive thought business sales revenue department company firm c-level".split(),
                             "team teams role roles position positions".split()),  # "our leadership team", "leadership roles"
              "excel": ("who you we".split(), ["at", "in a", "in the", "in this", "in your"]),  # "people who excel", "to excel in this role"
              "devops": (["azure"], []),  # a skill of its own
              "cypress": ([], "tx texas ca california".split()),
              "react": ([], ["quickly", "fast", "calmly", "swiftly", "promptly", "to change", "to changes", "to changing", "to feedback",
                             "to incidents", "to customer", "to customers", "to market", "to emergencies", "to unexpected"]),
              "flask": ("bottom conical volumetric vacuum erlenmeyer thermos shake culture".split(), []),
              "dart": (["blue"], []), "ajax": ([], ["systems"]),
              "first aid": ([], ["kit", "kits"]), "housekeeping": (["good"], []), "plumbing": (["the", "same", "data", "internal"], []),
              "clinical research": ([], ["guidelines", "tool"]), "event management": (["critical", "information and"], []), "data entry": (["duplicate", "manual"], []),
              "market research": ([], ["data", "firm", "firms", "company", "companies", "agency"]),
              "script writing": (["shell", "bash", "python", "test", "sql", "automation"], []),
              # the team next door, not the skill
              "ux design": ([], ["designers", "team", "teams"]), "ui design": ([], ["designers", "team", "teams", "ux design designers", "ux design team"]),
              "control systems": ("version source revision access document".split(), []),
              "design systems": ([], "that to which for and with using architecture architectures level integration".split()),
              "data engineering": (["with"], ["team", "teams"]), "data science": (["with"], ["team", "teams"]),
              "product management": ("with engineering marketing sales design and across between our".split(),
                                     "team teams and engineering design marketing sales technical".split()),
              "product design": ("with engineering marketing sales and".split(), ["team", "teams", "data"]),
              "product marketing": ("with sales marketing and".split(), ["team", "teams", "product", "and"]),
              "performance marketing": (["with"], ["platform", "platforms"]), "3d printing": (["our", "unlimited", "face of"], ["company"]),
              "patient care": (["end"], ["schedule"]), "applicant tracking systems": (["our", "secure"], []),
              "wealth management": ([], ["firm", "firms", "company"]), "freight forwarding": ([], ["company", "industry"])}
# "Built a Hotel Management System in Java" is a student's project, and "our inventory management software" a product.
A_PROGRAM = "system systems software platform platforms app application applications website portal tool tools".split()
# Products named after their maker: a bare "Tableau" is the tool, but "intern at Salesforce" or "SAP Labs India" is the employer.
EMPLOYERS = {"salesforce", "tableau", "hubspot", "sap", "shopify", "splunk", "datadog", "servicenow", "vmware", "zendesk", "okta", "uipath",
             "semrush", "databricks", "snowflake"}
EMPLOYER_NOT_BEFORE = r'(?<!(?<![a-z0-9])at )'
EMPLOYER_NOT_AFTER = r'(?![\s,-]+(?:inc|ltd|labs?|india|corp|corporation|technologies|hackathon)(?![a-z0-9]))'

SHORT_TITLES = {"hr", "qa", "ui", "ux", "ai", "ml", "bi"}  # other words of two letters are filler
TITLE_FILLER = {"and", "for", "the", "with", "our", "you", "are", "job", "role", "team", "remote", "full", "time"}

@lru_cache(maxsize=None)  # numpy cuts Python's own pattern cache to 50, so every search compiled all of them again
def skill_pattern(skill: str) -> re.Pattern:
    """Whole-skill match. Not \\b: it needs a letter after the final '+' of "c++", so c++, c# and .net never matched.
    Space, '-' and '/' are interchangeable, so "scikit learn", "problem-solving" and "ci cd" all count."""
    forms = UNAMBIGUOUS_FORMS.get(skill, [skill])
    body = "|".join(r'[\s/-]+'.join(map(re.escape, re.split(r'[\s/-]+', f))) for f in forms)
    start, end = r'(?<![a-z0-9])', r'(?![a-z0-9])'
    if skill in EMPLOYERS:
        start, end = EMPLOYER_NOT_BEFORE + start, end + EMPLOYER_NOT_AFTER
    if skill == "c":
        end = r'(?![a-z0-9+#]|\.[a-z])'  # not the start of c++, c# or c.net
    before, after = NOT_BESIDE.get(skill, ([], []))
    if skill.endswith(" management"):
        after = after + A_PROGRAM
    start = "".join(rf'(?<!(?<![a-z0-9]){re.escape(w)} )' for w in before) + start
    if after:
        end += rf'(?! (?:{"|".join(after)})(?![a-z0-9]))'
    return re.compile(f"{start}(?:{body}){end}")


# The first word of each way to write a skill. A text without any of them cannot name the skill, so its slower pattern is not tried.
FIRST_WORDS = {skill: {re.search(r"[a-z0-9]+", form)[0] for form in UNAMBIGUOUS_FORMS.get(skill, [skill])} for skill in ALL_SKILLS}

LISTED = {" ".join(re.split(r"[\s/-]+", skill)): skill for skill in ALL_SKILLS}  # as an item of a list is compared

# What a text says it does not have or need: "no experience in Java", "Kubernetes is not required"
# It starts only at a word and lists at most 10: tried from every letter, one 20,000-letter word froze the server for 5 s.
SKILL_WORDS = r"(?<!\S)[^\s.]\S*(?: (?:or|and|nor) [^\s.]\S*){0,9}"
NEGATED = re.compile(rf"\b(?:no|without|lack of|not) (?:(?:any|prior|previous|hands-on|much) )*(?:(?:experience|knowledge|exposure) (?:in|with|of|on|to)"
                     rf"|(?:familiar|worked|experienced) (?:with|in|on)) {SKILL_WORDS}"
                     rf"|{SKILL_WORDS} (?:(?:experience|knowledge) )?(?:is|are) not (?:required|needed|necessary|mandatory)")

# "Degree in computer science, statistics or a related field" names fields of study, any of which will do, not skills the job needs.
FIELDS_OF_STUDY = re.compile(r"\b(?:(?:bachelor|master)(?: ?s)?(?:/| degree\b| in\b| of\b| or\b)|degree in\b|diploma in\b|ph\.?d\b|(?:[bm]\.?sc?|[bm]\.?tech|b\.e)\.? in\b)"
                             r"(?:(?!\b(?:experience|skills|knowledge|proficien\w+)\b).){0,160}?"
                             r"\b(?:related|similar|equivalent|relevant|comparable|adjacent|quantitative|technical|other)\s+(?:\w+\s+){0,2}?"
                             r"(?:fields?|disciplines?|areas?|subjects?|degrees?|stem)\b")

JUNIOR = r"\b(junior|jr|entry[\s-]level|freshers?|interns?|internship|trainee|associate)\b"
LEVELS = {  # in a job title; the first that is found counts
    # not "Product Manager Intern" or "Lead Generation Executive"
    "senior": re.compile(r"^(?!.*\b(?:interns?|internship|freshers?|trainee)\b).*\b(senior|sr|lead(?! generation)|principal|manager|director|head)\b"),
    "mid": re.compile(r"\b(mid|intermediate)\b"),
    "junior": re.compile(JUNIOR),
}
# In a CV the word must belong to a job: "Team Lead, college fest" is a fresher.
RESUME_LEVELS = {
    "senior": re.compile(r"\b(?:senior|sr\.?|lead|principal) (?:\w+ ){0,2}(?:developer|engineer|analyst|designer|consultant|tester|"
                         r"scientist|accountant|associate|manager|executive|architect|administrator|recruiter|nurse|teacher)\b"
                         r"|\b(?:tech|technical) lead\b|\b(?:engineering|product|project|program|operations|sales|marketing|account|"
                         r"hr|finance|delivery|branch|store|general|regional) manager\b|\bdirector of\b"),
    "mid": re.compile(r"\bmid[\s-]level\b"),
    "junior": re.compile(JUNIOR),
}
# A job description also mentions other people ("report to the engineering manager"), so there the word must sit on the role.
ROLE = r"[\s-]+(level|role|position|developer|engineer|analyst|designer|consultant|tester|scientist|accountant|associate)"
DESCRIPTION_LEVELS = {  # junior first: "Freshers can apply. You will learn from a senior developer."
    "junior": re.compile(rf"\b(freshers?|internship|(junior|jr|entry|graduate|trainee){ROLE})\b"),
    "mid": re.compile(r"\b(mid|intermediate)[\s-]+level"),
    "senior": re.compile(rf"\b(senior|sr|principal){ROLE}\b"),  # not "senior engineers": those are colleagues
}


def level_of(text: str, levels: dict):
    return next((level for level, pattern in levels.items() if pattern.search(text.lower())), None)

# "3+ years", "2 - 4 yrs", "0 to 2 years"; group 1 is the least of them
YEARS = re.compile(r"(?<![\d.-])(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b")
ABOUT_US = re.compile(r"\b(our|we have|we bring|company|founded|established)\b")
STATED_YEARS = re.compile(r"(?<![\d.-])(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)(?: [\w-]+){0,4}? experience\b"
                          r"|\bexperience\W{1,3}(?:of )?(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\b")
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
# the rest of a month's name, not of any word: "Novartis 2018 - 2021" does not start in November
_DATE = rf"(?:(?P<m{{0}}>{'|'.join(MONTHS)})(?:uary|ruary|ch|il|e|y|ust|t|tember|ober|ember)?\.?,? ?|(?P<n{{0}}>0?[1-9]|1[0-2])/)?(?P<y{{0}}>(?:19|20)\d\d)"
DATE_RANGE = re.compile(rf"\b{_DATE.format(1)} ?(?:-|–|—|to|till|until) ?(?:(?P<now>present|current|now|today|till date|date)|{_DATE.format(2)})\b")
MAX_YEARS_ASKED = 15  # more is the age of a company


def years_asked(field: str, description: str) -> Optional[int]:
    """The least years of experience a job asks for: the recruiter's own field, or else what the text says about experience."""
    if found := YEARS.search(field.lower()):
        return int(found[1])
    asked = [int(m[1]) for sentence in re.split(r"[.!?;]\s|\n", description.lower()) if "experience" in sentence
             for m in YEARS.finditer(sentence) if not ABOUT_US.search(sentence[:m.start()])]
    return max((y for y in asked if y <= MAX_YEARS_ASKED), default=None)


def years_worked(experience: str, whole_text: str, now: datetime) -> Optional[float]:
    """Years of work a CV shows: what it states, or the dates in its Experience section added up, overlaps once. None
    when it shows neither, which is not the same as no experience."""
    stated = [float(m[1] or m[2]) for m in STATED_YEARS.finditer(" ".join(whole_text.lower().split()))]
    spans = []
    for d in DATE_RANGE.finditer(re.sub(r"[ \t]+", " ", experience.lower())):
        month = lambda i: MONTHS.index(d[f"m{i}"]) if d[f"m{i}"] else int(d[f"n{i}"]) - 1 if d[f"n{i}"] else None
        start = int(d["y1"]) * 12 + (month(1) or 0)
        end = now.year * 12 + now.month if d["now"] else int(d["y2"]) * 12 + (0 if month(2) is None else month(2) + 1)
        spans.append((start, end))
    worked, reached = 0, 0
    for start, end in sorted(spans):
        worked += max(0, end - max(start, reached))
        reached = max(reached, end)
    return max(stated + ([round(worked / 12, 1)] if spans else []), default=None)

SECTION_KEYWORDS = {  # the first that fits: "Academic Projects" are projects, "Professional Skills" are skills
    "projects": {"projects", "portfolio"},  # not "github": every contact line has it
    "skills": {"skills", "technologies", "technical", "competencies"},
    "summary": {"summary", "objective", "profile", "about"},
    "experience": {"experience", "work", "employment", "career", "professional"},
    "other": {"hobbies", "interests"},
    "education": {"education", "educational", "academic", "academics", "degree", "university", "college", "qualification", "qualifications"},
}
# The other keywords are also in names and job titles ("HCL Technologies", "Technical Lead", "Pune University"), and the
# dates below those are work. So they make a heading only in a line that has nothing but heading words.
CLEAR_HEADINGS = {"projects", "skills", "competencies", "summary", "objective", "experience", "employment"}
HEADING_WORDS = set().union(*SECTION_KEYWORDS.values()) | set(
    "a and of in the my me i key core other additional relevant personal history background details record information "
    "statement overview tools tool languages frameworks platforms databases stack programming expertise "
    "proficiency proficiencies knowledge strengths areas area training trainings certification certifications courses "
    "coursework achievements honors honours awards executive brief used known total years year".split())
DEGREE = re.compile(r"\W*(?:.*\b(?:university|college|institute)\b.*)?\b(?:b\.? ?tech|m\.? ?tech|b\.e|m\.e|b\.? ?sc|m\.? ?sc|b\.? ?com|m\.? ?com|"
                    r"bca|mca|bba|mba|ph\.?d|bachelor|bachelors|masters?(?:'s)? (?:of|in)|diploma in)\b")


# How much of the score (1.0 = 100 points) each part can add. Skills against fit was learned from labelled pairs (training/ranking.py).
# The rest is set by hand: that data has no job titles, and too few pairs with a level or missing years to learn from. Recruiters'
# decisions can teach all five later (scripts/learn_weights.py). The candidates page of a job shows these, so change them only here.
WEIGHTS = {"skills": 0.4, "fit": 0.6, "title": 0.08, "level": 0.05, "years": 0.05}  # years: taken off for each one missing
MOST_YEARS = 3  # that count as missing
ENOUGH_SKILLS = 3  # named by a job, for "has none of them" to mean the wrong field; one or two may just be worded differently


class NLPPipeline:
    def __init__(self):
        # Load a pre-trained BERT model optimized for semantic text similarity
        self.model = SentenceTransformer('all-MiniLM-L6-v2')
        # OCR reader is lazy-loaded on first use to avoid startup overhead
        self._ocr_reader = None

    @staticmethod
    def chunks(text: str) -> List[str]:
        """Pieces of at most 100 words, all about as long, so that a short last one does not count as much as a full one. MiniLM
        silently drops everything past 256 tokens; at 200 words that was a fifth of a CV. training/ranking.py cuts texts the same way."""
        words = text.split()
        size = max(1, math.ceil(len(words) / max(1, math.ceil(len(words) / 100))))
        return [" ".join(words[i:i + size]) for i in range(0, len(words), size)] or [""]

    @staticmethod
    @lru_cache(maxsize=1024)
    def _embed_text_cached(text: str):
        return nlp_pipeline.model.encode(nlp_pipeline.chunks(text), convert_to_tensor=True).mean(dim=0)

    def calculate_semantic_skill_match(self, required_skills: set, candidate_skills: set, must_have: tuple = ()) -> Dict[str, Any]:
        """For each required skill, check (a must-have counts double):
        1. In candidate_skills, or the language of one   → score = 1.0
        2. Same kind of skill via SEMANTIC_SKILL_GROUPS  → score = 0.85
        3. Related-skill bonus via SKILL_DEPENDENCIES    → score = 0.5
        4. No match                                      → score = 0.0

        Returns {"skill_match_ratio": float, "matched_skills": list, "missing_skills": list}.
        """
        total_score = 0.0
        matched_skills = []
        missing_skills = []
        candidate_skills = candidate_skills | {IMPLIED_LANGUAGES[s] for s in candidate_skills if s in IMPLIED_LANGUAGES}
        weights = {s: 2.0 if s in must_have else 1.0 for s in required_skills}

        for req_skill in sorted(required_skills):  # a set's own order changes at every start, and people see this list
            # --- Fast path: exact match ---
            if req_skill in candidate_skills:
                total_score += weights[req_skill]
                matched_skills.append(req_skill)
                continue

            # --- Semantic skill group fallback (0.85 partial credit) ---
            # A reviewed list, not the language model: it also took civil for mechanical engineering and SAP FI for SAP SD.
            if any(req_skill in group and group & candidate_skills for group in SEMANTIC_SKILL_GROUPS):
                total_score += 0.85 * weights[req_skill]
                matched_skills.append(req_skill)
                continue

            # --- Dependency-graph fallback (0.5 partial credit) ---
            if req_skill in SKILL_DEPENDENCIES:
                deps = SKILL_DEPENDENCIES[req_skill]
                if any(dep in candidate_skills for dep in deps):
                    total_score += 0.5 * weights[req_skill]
                    # Knowing Python earns half credit for Django, but Django is still a skill to learn.
                    missing_skills.append(req_skill)
                    continue

            # --- No match ---
            missing_skills.append(req_skill)

        # Use 80%-threshold denominator so 8/10 skills = full credit
        if len(required_skills) > 0:
            ratio = min(1.0, total_score / (sum(weights.values()) * 0.8))
        else:
            ratio = 0.0

        return {
            "skill_match_ratio": round(ratio, 4),
            "matched_skills": matched_skills,
            "missing_skills": missing_skills,
        }

    def normalize_aliases(self, text: str) -> str:
        """Apply ALIAS_MAP substitutions using case-insensitive regex word boundaries"""
        words = set(re.findall(r"[a-z0-9]+", text.lower()))
        for pattern, target, first_word in ALIASES:
            if first_word in words:
                text = pattern.sub(target, text)
        return text

    def _get_ocr_reader(self):
        """Lazy-load EasyOCR reader once on first use (avoids ~3 s startup cost)."""
        if self._ocr_reader is None:
            print("Loading EasyOCR model (first scanned PDF detected)...")
            self._ocr_reader = easyocr.Reader(['en'], gpu=False, verbose=False)
        return self._ocr_reader

    def read_pdf(self, file_path: str) -> dict:
        """pdf_text.py's answer in a process of its own; nothing when the file cannot be read within its limits."""
        if not _pdf_queue.acquire(blocking=False):
            raise ReaderBusy()
        try:
            if not _pdf_slots.acquire(timeout=MAX_PDF_WAIT):
                raise ReaderBusy()
            try:
                done = subprocess.run([sys.executable, PDF_READER, file_path], capture_output=True, timeout=MAX_PDF_SECONDS, check=True)
            finally:
                _pdf_slots.release()
            return json.loads(done.stdout)
        except (subprocess.SubprocessError, ValueError) as e:
            print(f"Unreadable PDF {file_path!r}: {e} {(getattr(e, 'stderr', None) or b'')[-300:]}")
            return {"text": "", "scans": []}
        finally:
            _pdf_queue.release()

    def extract_text_from_pdf(self, file_path: str) -> str:
        """The PDF's visible text; scanned pages (no text of their own) are read with OCR."""
        pdf = self.read_pdf(file_path)
        if not pdf["scans"]:
            return pdf["text"]
        if not _ocr_queue.acquire(blocking=False):
            raise ReaderBusy()
        try:
            print(f"  [OCR] No text layer in {file_path!r} — running EasyOCR")
            with _ocr_lock:  # two OCR runs, or two copies of the model, would need twice the memory the server has
                reader = self._get_ocr_reader()
                text = "\n".join(" ".join(reader.readtext(np.array(Image.open(io.BytesIO(base64.b64decode(png)))), detail=0, paragraph=True))
                                 for png in pdf["scans"])
            print(f"  [OCR] Extracted {len(text)} chars via EasyOCR")
            return f"{pdf['text']}\n{text}"
        except Exception as e:
            print(f"  [OCR] Failed for {file_path!r}: {e}")
            return pdf["text"]
        finally:
            _ocr_queue.release()

    def preprocess_text(self, text: str) -> str:
        """Clean and preprocess text"""
        text = re.sub(r'(?<!\S)[^\s@]+@\S+', ' ', text.lower())  # "py.singh@mail.com" is not Python
        text = re.sub(r'[^a-zA-Z0-9\s+#./-]', ' ', text)  # keep + # . / - for c++, c#, .net, ci/cd, scikit-learn
        text = re.sub(r'\s+', ' ', text)
        return text.strip()

    def extract_sections(self, text: str) -> Dict[str, str]:
        """Extract different sections from resume"""
        sections = {
            "header": "",
            "summary": "",
            "experience": "",
            "education": "",
            "skills": "",
            "projects": "",
            "other": ""
        }

        current_section = "header"
        for line in text.split('\n'):
            line_lower = line.lower().strip()
            title, _, rest = line_lower.partition(":")
            words = set(re.findall(r"[a-z]+", title))  # whole words: "Frameworks:" must not start the Experience section
            clear = words if words <= HEADING_WORDS else words & CLEAR_HEADINGS
            section = next((s for s, keywords in SECTION_KEYWORDS.items() if clear & keywords), None) if len(line_lower) < 50 else None
            if current_section == "experience" and len(line_lower) < 100 and DEGREE.match(line_lower):
                section = "education"  # a CV without that heading: studying is not work
            elif section == "skills" and rest.strip() and current_section in ("experience", "projects"):
                sections["skills"] += line + "\n"  # "Technologies: Java" inside a job: only this line, the next job follows
                continue
            current_section = section or current_section
            sections[current_section] += line + "\n"

        return sections

    def extract_skills(self, text: str) -> List[str]:
        """Extract skills from text using keyword matching"""
        text_lower = FIELDS_OF_STUDY.sub(" ", NEGATED.sub(" ", self.normalize_aliases(text).lower()))
        words = set(re.findall(r"[a-z0-9]+", text_lower))
        return sorted(skill for skill in ALL_SKILLS if FIRST_WORDS[skill] & words and skill_pattern(skill).search(text_lower))

    def resume_skills(self, text: str) -> List[str]:
        """Skills of a CV. Its first line is kept apart from the next, so "Karthik C" above "Python developer" is a name."""
        name, _, rest = text.strip().partition("\n")
        found = self.extract_skills(self.preprocess_text(f"{name} . {rest}"))
        # an item of its own in the Skills section needs no word beside it: there "Oracle" or "Recruitment" is a skill
        items = re.split(r"[,;|:•·()\n]", self.extract_sections(text)["skills"])
        listed = {LISTED.get(" ".join(re.split(r"[\s/-]+", self.preprocess_text(self.normalize_aliases(i)).strip(" .-/")))) for i in items}
        return found + sorted(listed - {None, *found})

    def calculate_skill_strength(self, text: str, skills: List[str]) -> Dict[str, float]:
        """Calculate skill strength based on frequency and context"""
        text = self.normalize_aliases(text)
        sections = self.extract_sections(text)
        strength_scores = {}

        for skill in skills:
            base_score = 35.0  # Base score for simply possessing the skill
            earned_points = 0.0

            for section_name, section_text in sections.items():
                if not section_text:
                    continue

                count = len(skill_pattern(skill).findall(self.preprocess_text(section_text)))  # as extract_skills read it
                
                if count > 0:
                    # Give points based on which section it's in (with diminishing returns for spamming)
                    if section_name == "experience":
                        earned_points += 20.0 * (1 + np.log1p(count - 1))
                    elif section_name == "projects":
                        earned_points += 15.0 * (1 + np.log1p(count - 1))
                    elif section_name == "skills":
                        earned_points += 10.0 # Flat points for just listing it once
                    else:
                        earned_points += 5.0 * (1 + np.log1p(count - 1))

            if earned_points > 0:
                strength_scores[skill] = round(min(95.0, base_score + earned_points), 2)
            else:
                strength_scores[skill] = 35.0

        return strength_scores

    def calculate_similarity(self, text1: str, text2: str) -> float:
        """Calculate semantic similarity using BERT embeddings"""
        try:
            similarity = util.cos_sim(self._embed_text_cached(text1), self._embed_text_cached(text2)).item()
            return float(similarity)
        except Exception as e:
            print(f"Similarity error: {e}")
            return 0.0

    def match_resume_to_job(self, resume_text: str, job_description: str,
                            resume_skills: List[str], job_skills: List[str],
                            job_title: str = "", must_have: tuple = (), experience: str = "") -> Dict[str, Any]:
        """Match resume to job description by skills and by meaning.

        Scoring breakdown:
          - 40 %  Skill match ratio (exact → same group → dependency fallback), technical skills only: "good communication"
                  is in every ad. A job that names none we know is compared by meaning alone.
          - 60 %  Full-text semantic similarity (BERT cosine of resume vs JD)
          - +8 %  Job title keyword found in resume header / summary
          - +5 %  Seniority level alignment (junior / mid / senior)
          - −5 %  For each year of experience missing, when both sides state theirs; at most −15 %
          - ×0.3  Penalty multiplier when the job names 3 or more technical skills and the resume matches none
        How much each part counts is in WEIGHTS.
        """
        # 1. Text Similarity
        text_similarity = self.calculate_similarity(resume_text, job_description)

        # 2. Semantic Skill Match Ratio
        resume_skills_lower = set(s.lower() for s in resume_skills)
        job_skills_lower = set(s.lower() for s in job_skills)

        technical = job_skills_lower - SOFT_SKILLS
        skill_match_ratio = self.calculate_semantic_skill_match(technical, resume_skills_lower, must_have)["skill_match_ratio"]
        listed = self.calculate_semantic_skill_match(job_skills_lower, resume_skills_lower)  # soft skills too, to show
        matched_skills, missing_skills = listed["matched_skills"], listed["missing_skills"]

        parts = ({"skills": skill_match_ratio * WEIGHTS["skills"], "fit": text_similarity * WEIGHTS["fit"]} if technical
                 else {"fit": text_similarity})
        combined_score = sum(parts.values())

        # 3. Job Title Match Bonus (+0.08)
        sections = self.extract_sections(resume_text)
        header_summary = (sections.get("header", "") + " " + sections.get("summary", "")).lower()
        title_match_bonus = 0.0
        if job_title:
            # whole words, without filler: "and" or "intern" (inside "international") is not a title match
            job_title_words = [w for w in re.findall(r'\b\w+\b', job_title.lower()) if w in SHORT_TITLES or len(w) > 2 and w not in TITLE_FILLER]
            if any(re.search(rf"\b{re.escape(word)}\b", header_summary) for word in job_title_words):
                title_match_bonus = WEIGHTS["title"]
                combined_score += title_match_bonus

        # 4. Seniority Alignment Bonus (+0.05)
        job_seniority = level_of(job_title, LEVELS) or level_of(job_description, DESCRIPTION_LEVELS)
        seniority_bonus = 0.0
        if job_seniority and level_of(resume_text, RESUME_LEVELS) == job_seniority:
            seniority_bonus = WEIGHTS["level"]
            combined_score += seniority_bonus

        # 5. Years of experience, only when the job asks for some and the resume shows how many there are
        asked = years_asked(experience, job_description)
        worked = years_worked(sections["experience"], resume_text, datetime.utcnow()) if asked else None
        short = max(0.0, asked - worked) if worked is not None else 0.0
        years_penalty = WEIGHTS["years"] * min(MOST_YEARS, short) if short > 0.5 else 0.0
        combined_score -= years_penalty

        # 6. Irrelevant Match Penalty
        if len(technical) >= ENOUGH_SKILLS and skill_match_ratio == 0.0:
            combined_score *= 0.3

        # Clamp between 0.0 and 1.0; never a perfect score while the job still lists skills to learn
        combined_score = max(0.0, min(0.95 if missing_skills else 1.0, combined_score))

        return {
            "similarity_score": round(combined_score * 100, 2),
            "skill_match_ratio": round(skill_match_ratio * 100, 2),
            # points each part added, so a ranking can be explained (before the no-skills penalty and the cap)
            "parts": {name: round(points * 100) for name, points in
                      {**parts, "title": title_match_bonus, "level": seniority_bonus, "years": -years_penalty}.items()},
            "years": {"asked": asked, "has": worked} if asked else None,
            "matched_skills": matched_skills,
            "missing_skills": missing_skills,
        }

    def get_skill_recommendations(self, current_skills: List[str], num_recommendations: int = 5) -> List[str]:
        """Get highly specific technical recommendations based on the user's primary programming domains"""
        current_skills_lower = set(s.lower() for s in current_skills)
        domain_scores = {}
        
        # Determine the user's technical field based on their current skills
        for domain, domain_skill_list in DOMAIN_SKILLS.items():
            matches = sum(1 for s in domain_skill_list if s in current_skills_lower)
            if matches > 0:
                domain_scores[domain] = matches / len(domain_skill_list)
                
        # A field we know no skills for gets no guess; a resume with no skills at all starts with the basics
        if not domain_scores and current_skills_lower:
            return []
        if not domain_scores:
            fallback = ["python", "javascript", "sql", "git", "html"]
            return [f for f in fallback if f not in current_skills_lower][:num_recommendations]
            
        # Get up to 2 top domains (e.g., if they are strongly Data Science and Backend)
        top_domains = sorted(domain_scores.items(), key=lambda x: x[1], reverse=True)[:2]
        
        recommendations = []
        for domain, _ in top_domains:
            # Recommend the missing exact technical skills from this specific domain!
            for skill in DOMAIN_SKILLS[domain]:
                if skill not in current_skills_lower and skill not in recommendations:
                    recommendations.append(skill)
                    
        return recommendations[:num_recommendations]


# Initialize NLP pipeline
nlp_pipeline = NLPPipeline()


def read_resume_pdf(content: bytes) -> Tuple[str, str, List[str]]:
    """Saves an uploaded PDF and returns (file path, its text, its skills)."""
    file_path = f"{UPLOAD_DIR}/{uuid.uuid4()}.pdf"  # never the client's filename (it can contain "../"); "/" so paths work on every OS
    with open(file_path, "wb") as f:
        f.write(content)
    try:
        text = nlp_pipeline.extract_text_from_pdf(file_path)
    except ReaderBusy:
        os.remove(file_path)
        raise HTTPException(status_code=503, detail="We're reading other CVs right now. Try again in a minute.")
    if not text.strip():
        os.remove(file_path)
        # counted against the upload limit: reading a file made to be slow keeps the server busy for 20 seconds
        raise Counted(status_code=422, detail="We couldn't read any text in this PDF. If it has a password, save a copy "
                                              "without one; if it's a photo, try a clearer scan.")
    return file_path, text, nlp_pipeline.resume_skills(text)
