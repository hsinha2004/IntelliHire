"""Resume parsing, skill extraction and resume-to-job matching."""
import base64
import io
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from functools import lru_cache
from typing import Any, Dict, List, Tuple

import easyocr
import numpy as np
from fastapi import HTTPException
from PIL import Image
from sentence_transformers import SentenceTransformer, util

from core import UPLOAD_DIR

PDF_READER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pdf_text.py")
MAX_PDF_SECONDS = 20  # an ordinary CV takes about one, a file built to be slow never ends
_pdf_slots = threading.BoundedSemaphore(2)  # each may use pdf_text.MEMORY_LIMIT_BYTES
_ocr_lock = threading.Lock()  # one page needs about as much memory as the server has
# Each scanned CV waiting for OCR holds one of the API's 40 threads, and every request needs one: past this many
# waiting, uploads are turned away, so a burst of scanned PDFs cannot stall the whole site.
MAX_OCR_QUEUE = 3
_ocr_queue = threading.BoundedSemaphore(MAX_OCR_QUEUE)


class OcrBusy(Exception):
    """Too many scanned CVs are already waiting for OCR."""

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
# longest first, so "node.js" is read before "js"
ALIASES = [(re.compile(r'(?<![a-zA-Z0-9])' + re.escape(alias) + r'(?![a-zA-Z0-9])', re.IGNORECASE), target)
           for alias, target in sorted(ALIAS_MAP.items(), key=lambda x: len(x[0]), reverse=True)]

# ============== NLP PIPELINE ==============

# Skills whose name is also an everyday word ("go to market", "R&D", "spend less time") or a company ("Adobe India
# Hackathon") count only when written unambiguously. After changing these, run scripts/recheck_skill.py on the server.
UNAMBIGUOUS_FORMS = {"go": ["golang", "go lang", "go language", "go programming"],
                     "r": ["r programming", "r language", "rstudio", "r studio"],
                     "less": ["less css", "lesscss"],  # 1 in 11 job posts said "less" as a word, never the tool
                     # "Spring 2024", "please express your interest", "Sem 5": counted only by full name or beside a related tool
                     "spring": ["spring boot", "springboot", "java spring", "spring java", "spring hibernate", "hibernate spring"]
                               + [f"spring {p}" for p in ("framework", "mvc", "cloud", "security", "data jpa", "batch", "webflux")],
                     "express": ["expressjs", "nodejs express", "express nodejs", "react express", "express react",
                                 "mongodb express", "express mongodb", "express framework"],
                     "sem": ["search engine marketing", "seo sem", "sem seo", "seo and sem", "sem and seo", "sem campaigns",
                             "sem ppc", "ppc sem"],
                     # "our recruitment process" is in ads for any job
                     "recruitment": [f"{p} recruitment" for p in ("end to end", "full cycle", "technical", "it", "bulk", "campus",
                                                                  "volume", "talent")]
                                    + [f"recruitment {p}" for p in ("lifecycle", "life cycle", "and selection", "strategy",
                                                                    "management", "specialist", "executive", "coordinator")],
                     "adobe": [f"adobe {p}" for p in ("photoshop", "illustrator", "indesign", "xd", "premiere", "after effects",
                                                      "lightroom", "audition", "animate", "acrobat", "creative suite",
                                                      "creative cloud", "analytics", "experience manager", "aem", "firefly")]}
# Products named after their maker: a bare "Tableau" is the tool, but "intern at Oracle" or "SAP Labs India" is the employer.
EMPLOYERS = {"salesforce", "tableau", "hubspot", "oracle", "sap"}
EMPLOYER_NOT_BEFORE = r'(?<!(?<![a-z0-9])at )'
EMPLOYER_NOT_AFTER = r'(?![\s,-]+(?:inc|ltd|labs?|india|corp|corporation|technologies|hackathon)(?![a-z0-9]))'

TITLE_FILLER = {"and", "for", "the", "with", "our", "you", "are", "job", "role", "team", "remote", "full", "time"}

@lru_cache(maxsize=None)  # numpy cuts Python's own pattern cache to 50, so every search compiled all 270 again
def skill_pattern(skill: str) -> re.Pattern:
    """Whole-skill match. Not \\b: it needs a letter after the final '+' of "c++", so c++, c# and .net never matched.
    Space, '-' and '/' are interchangeable, so "scikit learn", "problem-solving" and "ci cd" all count."""
    forms = UNAMBIGUOUS_FORMS.get(skill, [skill])
    body = "|".join(r'[\s/-]+'.join(map(re.escape, re.split(r'[\s/-]+', f))) for f in forms)
    if skill in EMPLOYERS:
        return re.compile(EMPLOYER_NOT_BEFORE + r'(?<![a-z0-9])(?:' + body + r')(?![a-z0-9])' + EMPLOYER_NOT_AFTER)
    return re.compile(r'(?<![a-z0-9])(?:' + body + r')(?![a-z0-9])')

LEVELS = {  # in a job title or a resume; the first that is found counts
    "senior": re.compile(r"\b(senior|sr|lead|principal|manager|director|head)\b"),
    "mid": re.compile(r"\b(mid|intermediate)\b"),
    "junior": re.compile(r"\b(junior|jr|entry|fresher|intern|associate)\b"),
}
# A job description also mentions other people ("report to the engineering manager"), so there the word must sit on the role.
ROLE = r"[\s-]+(level|role|position|developer|engineer|analyst|designer|consultant|tester|scientist|accountant|associate)"
DESCRIPTION_LEVELS = {
    "senior": re.compile(rf"\b(senior|sr|principal){ROLE}\b"),  # not "senior engineers": those are colleagues
    "mid": re.compile(r"\b(mid|intermediate)[\s-]+level"),
    "junior": re.compile(rf"\b(freshers?|internship|(junior|jr|entry|graduate|trainee){ROLE})\b"),
}


def level_of(text: str, levels: dict):
    return next((level for level, pattern in levels.items() if pattern.search(text.lower())), None)

class NLPPipeline:
    def __init__(self):
        # Load a pre-trained BERT model optimized for semantic text similarity
        self.model = SentenceTransformer('all-MiniLM-L6-v2')
        # OCR reader is lazy-loaded on first use to avoid startup overhead
        self._ocr_reader = None

    @staticmethod
    @lru_cache(maxsize=1024)
    def _embed_text_cached(text: str):
        """Mean of ~200-word chunk embeddings: MiniLM silently drops everything past 256 tokens."""
        words = text.split()
        chunks = [" ".join(words[i:i + 200]) for i in range(0, len(words), 200)] or [""]
        return nlp_pipeline.model.encode(chunks, convert_to_tensor=True).mean(dim=0)

    def calculate_semantic_skill_match(self, required_skills: set, candidate_skills: set) -> Dict[str, Any]:
        """For each required skill, check:
        1. Exact match in candidate_skills               → score = 1.0
        2. Same kind of skill via SEMANTIC_SKILL_GROUPS  → score = 0.85
        3. Related-skill bonus via SKILL_DEPENDENCIES    → score = 0.5
        4. No match                                      → score = 0.0

        Returns {"skill_match_ratio": float, "matched_skills": list, "missing_skills": list}.
        """
        total_score = 0.0
        matched_skills = []
        missing_skills = []

        for req_skill in required_skills:
            # --- Fast path: exact match ---
            if req_skill in candidate_skills:
                total_score += 1.0
                matched_skills.append(req_skill)
                continue

            # --- Semantic skill group fallback (0.85 partial credit) ---
            # A reviewed list, not the language model: it also took civil for mechanical engineering and SAP FI for SAP SD.
            if any(req_skill in group and group & candidate_skills for group in SEMANTIC_SKILL_GROUPS):
                total_score += 0.85
                matched_skills.append(req_skill)
                continue

            # --- Dependency-graph fallback (0.5 partial credit) ---
            if req_skill in SKILL_DEPENDENCIES:
                deps = SKILL_DEPENDENCIES[req_skill]
                if any(dep in candidate_skills for dep in deps):
                    total_score += 0.5
                    # Knowing Python earns half credit for Django, but Django is still a skill to learn.
                    missing_skills.append(req_skill)
                    continue

            # --- No match ---
            missing_skills.append(req_skill)

        # Use 80%-threshold denominator so 8/10 skills = full credit
        if len(required_skills) > 0:
            ratio = min(1.0, total_score / (len(required_skills) * 0.8))
        else:
            ratio = 0.0

        return {
            "skill_match_ratio": round(ratio, 4),
            "matched_skills": matched_skills,
            "missing_skills": missing_skills,
        }

    def normalize_aliases(self, text: str) -> str:
        """Apply ALIAS_MAP substitutions using case-insensitive regex word boundaries"""
        for pattern, target in ALIASES:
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
        try:
            with _pdf_slots:
                done = subprocess.run([sys.executable, PDF_READER, file_path], capture_output=True, timeout=MAX_PDF_SECONDS, check=True)
            return json.loads(done.stdout)
        except (subprocess.SubprocessError, ValueError) as e:
            print(f"Unreadable PDF {file_path!r}: {e} {(getattr(e, 'stderr', None) or b'')[-300:]}")
            return {"text": "", "scans": []}

    def extract_text_from_pdf(self, file_path: str) -> str:
        """The PDF's visible text; a scan (no text of its own) is read with OCR."""
        pdf = self.read_pdf(file_path)
        if not pdf["scans"]:
            return pdf["text"]
        if not _ocr_queue.acquire(blocking=False):
            raise OcrBusy()
        try:
            print(f"  [OCR] No text layer in {file_path!r} — running EasyOCR")
            reader = self._get_ocr_reader()
            with _ocr_lock:  # two OCR runs at once would need twice the memory the server has
                text = "\n".join(" ".join(reader.readtext(np.array(Image.open(io.BytesIO(base64.b64decode(png)))), detail=0, paragraph=True))
                                 for png in pdf["scans"])
            print(f"  [OCR] Extracted {len(text)} chars via EasyOCR")
            return text
        except Exception as e:
            print(f"  [OCR] Failed for {file_path!r}: {e}")
            return pdf["text"]
        finally:
            _ocr_queue.release()

    def preprocess_text(self, text: str) -> str:
        """Clean and preprocess text"""
        text = text.lower()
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

        lines = text.split('\n')
        current_section = "header"

        section_keywords = {
            "summary": ["summary", "objective", "profile", "about"],
            "experience": ["experience", "work", "employment", "career", "professional"],
            "education": ["education", "academic", "degree", "university", "college"],
            "skills": ["skills", "technologies", "technical", "competencies"],
            "projects": ["projects", "portfolio"]  # not "github": every contact line has it
        }

        for line in lines:
            line_lower = line.lower().strip()
            for section, keywords in section_keywords.items():
                # whole words: "Frameworks:" must not start the Experience section
                if len(line_lower) < 50 and any(re.search(rf"\b{keyword}\b", line_lower) for keyword in keywords):
                    current_section = section
                    break
            sections[current_section] += line + "\n"

        return sections

    def extract_skills(self, text: str) -> List[str]:
        """Extract skills from text using keyword matching"""
        text = self.normalize_aliases(text)
        text_lower = text.lower()
        found_skills = set()

        for skill in ALL_SKILLS:
            if skill_pattern(skill).search(text_lower):
                found_skills.add(skill)

        return list(found_skills)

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

                count = len(skill_pattern(skill).findall(section_text.lower()))
                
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
                            job_title: str = "") -> Dict[str, Any]:
        """Match resume to job description by skills and by meaning.

        Scoring breakdown:
          - 60 %  Skill match ratio (exact → same group → dependency fallback)
          - 40 %  Full-text semantic similarity (BERT cosine of resume vs JD)
          - +8 %  Job title keyword found in resume header / summary
          - +5 %  Seniority level alignment (junior / mid / senior)
          - ×0.3  Penalty multiplier when skill_match_ratio is exactly 0
        """
        # 1. Text Similarity (40% weight)
        text_similarity = self.calculate_similarity(resume_text, job_description)

        # 2. Semantic Skill Match Ratio (60% weight)
        resume_skills_lower = set(s.lower() for s in resume_skills)
        job_skills_lower = set(s.lower() for s in job_skills)

        semantic_result = self.calculate_semantic_skill_match(
            job_skills_lower, resume_skills_lower
        )
        skill_match_ratio = semantic_result["skill_match_ratio"]
        matched_skills = semantic_result["matched_skills"]
        missing_skills = semantic_result["missing_skills"]

        combined_score = (text_similarity * 0.4) + (skill_match_ratio * 0.6)

        # 3. Job Title Match Bonus (+0.08)
        sections = self.extract_sections(resume_text)
        header_summary = (sections.get("header", "") + " " + sections.get("summary", "")).lower()
        title_match_bonus = 0.0
        if job_title:
            # whole words, without filler: "and" or "intern" (inside "international") is not a title match
            job_title_words = [w for w in re.findall(r'\b\w+\b', job_title.lower()) if len(w) > 2 and w not in TITLE_FILLER]
            if any(re.search(rf"\b{re.escape(word)}\b", header_summary) for word in job_title_words):
                title_match_bonus = 0.08
                combined_score += title_match_bonus

        # 4. Seniority Alignment Bonus (+0.05)
        job_seniority = level_of(job_title, LEVELS) or level_of(job_description, DESCRIPTION_LEVELS)
        seniority_bonus = 0.0
        if job_seniority and level_of(resume_text, LEVELS) == job_seniority:
            seniority_bonus = 0.05
            combined_score += seniority_bonus

        # 5. Irrelevant Match Penalty
        if skill_match_ratio == 0.0:
            combined_score *= 0.3

        # Clamp between 0.0 and 1.0; never a perfect score while the job still lists skills to learn
        combined_score = max(0.0, min(0.95 if missing_skills else 1.0, combined_score))

        return {
            "similarity_score": round(combined_score * 100, 2),
            "text_similarity": round(text_similarity * 100, 2),
            "skill_match_ratio": round(skill_match_ratio * 100, 2),
            # points each part added, so a ranking can be explained (before the no-skills penalty and the cap)
            "parts": {"skills": round(skill_match_ratio * 60), "fit": round(text_similarity * 40),
                      "title": round(title_match_bonus * 100), "level": round(seniority_bonus * 100)},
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
                
        # Fallback to foundational tech skills if the resume is basically blank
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
    """Saves an uploaded PDF and returns (file path, its text with aliases normalised, its skills)."""
    file_path = f"{UPLOAD_DIR}/{uuid.uuid4()}.pdf"  # never the client's filename (it can contain "../"); "/" so paths work on every OS
    with open(file_path, "wb") as f:
        f.write(content)
    try:
        text = nlp_pipeline.normalize_aliases(nlp_pipeline.extract_text_from_pdf(file_path))
    except OcrBusy:
        os.remove(file_path)
        raise HTTPException(status_code=503, detail="We're reading other scanned CVs right now. Try again in a minute.")
    if not text.strip():
        os.remove(file_path)
        raise HTTPException(status_code=422, detail="We couldn't read any text in this PDF. If it has a password, save a copy "
                                                    "without one; if it's a photo, try a clearer scan.")
    return file_path, text, nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text))
