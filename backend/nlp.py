"""Resume parsing, skill extraction and resume-to-job matching."""
import io
import json
import os
import re
import threading
import uuid
from functools import lru_cache
from typing import Any, Dict, List, Tuple

import easyocr
import fitz  # PyMuPDF — pure-Python PDF renderer, no system binary needed
import numpy as np
import pdfplumber
from PIL import Image
from sentence_transformers import SentenceTransformer, util

from core import UPLOAD_DIR, db

# Resumes are 1-2 pages; reading more lets one long scanned PDF tie up the server.
MAX_PDF_PAGES = 5
# OCR is the expensive path: measured on one A4 page, 1684 px took 1.6 GB and 11 s, 1200 px 0.9 GB and 7 s
# with the same words read. The server has 908 MB of RAM, so OCR stays small, short and one at a time.
MAX_OCR_PAGES = 2
MAX_OCR_SIDE_PX = 1200
_ocr_lock = threading.Lock()

# Configurable threshold for BERT semantic skill matching.
# Skills with cosine similarity >= this value are considered semantically equivalent.
# Tune between 0.70 (lenient) and 0.85 (strict). Default 0.65 balances precision/recall.
SEMANTIC_SIMILARITY_THRESHOLD = 0.65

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

# Try to load dynamic skills from MongoDB (Open Skills)
try:
    if "open_skills" in db.list_collection_names():
        open_docs = list(db["open_skills"].find({}, {"name": 1}))
        if open_docs:
            ALL_SKILLS |= {doc["name"].lower() for doc in open_docs if "name" in doc}  # add to the JSON list, never replace it
            print(f"Loaded {len(ALL_SKILLS)} skills from Open Skills MongoDB collection.")
except Exception as e:
    print(f"Warning: Could not load Open Skills from MongoDB. Using JSON fallback. {e}")

# ============== NLP PIPELINE ==============

# Skills whose name is also an everyday word ("go to market", "R&D") count only when written unambiguously.
UNAMBIGUOUS_FORMS = {"go": ["golang", "go lang", "go language", "go programming"],
                     "r": ["r programming", "r language", "rstudio", "r studio"]}

def skill_pattern(skill: str) -> str:
    """Whole-skill match. Not \\b: it needs a letter after the final '+' of "c++", so c++, c# and .net never matched.
    Space, '-' and '/' are interchangeable, so "scikit learn", "problem-solving" and "ci cd" all count."""
    forms = UNAMBIGUOUS_FORMS.get(skill, [skill])
    body = "|".join(r'[\s/-]+'.join(map(re.escape, re.split(r'[\s/-]+', f))) for f in forms)
    return r'(?<![a-z0-9])(?:' + body + r')(?![a-z0-9])'

class NLPPipeline:
    def __init__(self):
        # Load a pre-trained BERT model optimized for semantic text similarity
        self.model = SentenceTransformer('all-MiniLM-L6-v2')
        # Pre-compute embeddings for every known skill at startup (run once)
        self.skill_embeddings = {}
        self._precompute_skill_embeddings()
        # OCR reader is lazy-loaded on first use to avoid startup overhead
        self._ocr_reader = None

    # ------------------------------------------------------------------
    # Startup: pre-compute & cache embeddings for ALL known skills
    # ------------------------------------------------------------------
    def _precompute_skill_embeddings(self):
        """Encode every skill in ALL_SKILLS once at startup and store the
        tensor so we never re-encode the fixed dictionary on every request."""
        skills = list(ALL_SKILLS)
        embeddings = self.model.encode(skills, convert_to_tensor=True)
        for skill, embedding in zip(skills, embeddings):
            self.skill_embeddings[skill] = embedding
        print(f"Pre-computed embeddings for {len(skills)} skills.")

    # ------------------------------------------------------------------
    # Per-skill embedding with LRU cache (for candidate / ad-hoc skills)
    # ------------------------------------------------------------------
    @staticmethod
    @lru_cache(maxsize=512)
    def _get_skill_embedding_cached(skill: str):
        """Cache individual skill embeddings to avoid recomputation.
        Uses the global nlp_pipeline instance (set after __init__)."""
        # We reach for the global instance here because lru_cache cannot
        # cache bound methods (self makes every call unique).
        return nlp_pipeline.model.encode(skill, convert_to_tensor=True)

    def get_skill_embedding(self, skill: str):
        """Return embedding for *skill*. Uses pre-computed dict first,
        falls back to the LRU-cached encoder for unknown skills."""
        if skill in self.skill_embeddings:
            return self.skill_embeddings[skill]
        return NLPPipeline._get_skill_embedding_cached(skill)

    @staticmethod
    @lru_cache(maxsize=1024)
    def _embed_text_cached(text: str):
        """Mean of ~200-word chunk embeddings: MiniLM silently drops everything past 256 tokens."""
        words = text.split()
        chunks = [" ".join(words[i:i + 200]) for i in range(0, len(words), 200)] or [""]
        return nlp_pipeline.model.encode(chunks, convert_to_tensor=True).mean(dim=0)

    # ------------------------------------------------------------------
    # Semantic skill match ratio (replaces exact-only matching)
    # ------------------------------------------------------------------
    def calculate_semantic_skill_match(
        self,
        required_skills: set,
        candidate_skills: set,
        threshold: float = SEMANTIC_SIMILARITY_THRESHOLD
    ) -> Dict[str, Any]:
        """For each required skill, check:
        1. Exact match in candidate_skills         → score = 1.0
        2. Semantic match via BERT cosine sim       → score = similarity
        3. Related-skill bonus via SKILL_DEPENDENCIES → score = 0.5
        4. No match                                 → score = 0.0

        Returns {"skill_match_ratio": float, "matched_skills": list,
                 "missing_skills": list, "match_details": list}.
        """
        total_score = 0.0
        match_details = []
        matched_skills = []
        missing_skills = []

        for req_skill in required_skills:
            # --- Fast path: exact match ---
            if req_skill in candidate_skills:
                total_score += 1.0
                matched_skills.append(req_skill)
                match_details.append({
                    "required": req_skill,
                    "matched_with": req_skill,
                    "match_type": "exact",
                    "score": 1.0
                })
                continue

            # --- BERT semantic fallback ---
            best_match = None
            best_sim = 0.0
            req_emb = self.get_skill_embedding(req_skill)

            for cand_skill in candidate_skills:
                cand_emb = self.get_skill_embedding(cand_skill)
                sim = util.cos_sim(cand_emb, req_emb).item()
                if sim > best_sim:
                    best_sim = sim
                    best_match = cand_skill

            if best_sim >= threshold:
                total_score += best_sim  # partial credit
                matched_skills.append(req_skill)
                match_details.append({
                    "required": req_skill,
                    "matched_with": best_match,
                    "match_type": "semantic",
                    "score": round(best_sim, 4)
                })
                continue

            # --- Semantic skill group fallback (0.85 partial credit) ---
            # Catches pairs like PostgreSQL↔SQL, Pandas↔Data Analysis where
            # BERT single-word cosine is unreliable but domain equivalence is known.
            group_match = None
            for group in SEMANTIC_SKILL_GROUPS:
                if req_skill in group:
                    for cand_skill in candidate_skills:
                        if cand_skill in group and cand_skill != req_skill:
                            group_match = cand_skill
                            break
                if group_match:
                    break

            if group_match:
                total_score += 0.85
                matched_skills.append(req_skill)
                match_details.append({
                    "required": req_skill,
                    "matched_with": group_match,
                    "match_type": "semantic_group",
                    "score": 0.85
                })
                continue

            # --- Dependency-graph fallback (0.5 partial credit) ---
            if req_skill in SKILL_DEPENDENCIES:
                deps = SKILL_DEPENDENCIES[req_skill]
                if any(dep in candidate_skills for dep in deps):
                    total_score += 0.5
                    dep_match = next(dep for dep in deps if dep in candidate_skills)
                    # Knowing Python earns half credit for Django, but Django is still a skill to learn.
                    missing_skills.append(req_skill)
                    match_details.append({
                        "required": req_skill,
                        "matched_with": dep_match,
                        "match_type": "dependency",
                        "score": 0.5
                    })
                    continue

            # --- No match ---
            missing_skills.append(req_skill)
            match_details.append({
                "required": req_skill,
                "matched_with": None,
                "match_type": "none",
                "score": 0.0
            })

        # Use 80%-threshold denominator so 8/10 skills = full credit
        if len(required_skills) > 0:
            ratio = min(1.0, total_score / (len(required_skills) * 0.8))
        else:
            ratio = 0.0

        return {
            "skill_match_ratio": round(ratio, 4),
            "matched_skills": matched_skills,
            "missing_skills": missing_skills,
            "match_details": match_details
        }

    def normalize_aliases(self, text: str) -> str:
        """Apply ALIAS_MAP substitutions using case-insensitive regex word boundaries"""
        normalized = text
        for alias, target in sorted(ALIAS_MAP.items(), key=lambda x: len(x[0]), reverse=True):
            pattern = r'(?<![a-zA-Z0-9])' + re.escape(alias) + r'(?![a-zA-Z0-9])'
            normalized = re.sub(pattern, target, normalized, flags=re.IGNORECASE)
        return normalized

    def _get_ocr_reader(self):
        """Lazy-load EasyOCR reader once on first use (avoids ~3 s startup cost)."""
        if self._ocr_reader is None:
            print("Loading EasyOCR model (first scanned PDF detected)...")
            self._ocr_reader = easyocr.Reader(['en'], gpu=False, verbose=False)
        return self._ocr_reader

    def extract_text_from_pdf(self, file_path: str) -> str:
        """Extract text from PDF.

        Strategy:
          1. Try pdfplumber for fast text-layer extraction (works for digital PDFs).
          2. If that yields < 50 chars (scanned image PDF), fall back to EasyOCR
             which rasterises each page and runs a neural OCR model.
        """
        text = ""
        try:
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages[:MAX_PDF_PAGES]:
                    page_text = page.extract_text()
                    if page_text:
                        text += page_text + "\n"
        except Exception as e:
            print(f"pdfplumber error: {e}")

        # OCR fallback for scanned / image-only PDFs
        if len(text.strip()) < 50:
            try:
                print(f"  [OCR] No text layer in {file_path!r} — running EasyOCR")
                reader = self._get_ocr_reader()
                # Use PyMuPDF (fitz) to render each page to a PIL Image
                doc = fitz.open(file_path)
                ocr_parts = []
                with _ocr_lock:  # two OCR runs at once would need twice the memory the server has
                    for page in doc.pages(0, min(MAX_OCR_PAGES, doc.page_count)):
                        # capped size: the uploader sets the page size, and OCR memory grows with pixels
                        zoom = min(2, MAX_OCR_SIDE_PX / max(page.rect.width, page.rect.height, 1))
                        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                        img = Image.open(io.BytesIO(pix.tobytes("png")))
                        img_np = np.array(img)
                        results = reader.readtext(img_np, detail=0, paragraph=True)
                        ocr_parts.append(" ".join(results))
                doc.close()
                text = "\n".join(ocr_parts)
                print(f"  [OCR] Extracted {len(text)} chars via EasyOCR")
            except Exception as e:
                print(f"  [OCR] Failed for {file_path!r}: {e}")

        return text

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
            "projects": ["projects", "portfolio", "github"]
        }

        for line in lines:
            line_lower = line.lower().strip()
            for section, keywords in section_keywords.items():
                if any(keyword in line_lower for keyword in keywords) and len(line_lower) < 50:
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
            if re.search(skill_pattern(skill), text_lower):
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

                count = len(re.findall(skill_pattern(skill), section_text.lower()))
                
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

    def generate_learning_path(self, skill_gaps: List[str], current_skills: List[str]) -> List[str]:
        """Generate personalized learning path based on skill gaps"""
        learning_path = []
        current_skills_lower = set(s.lower() for s in current_skills)

        for gap in skill_gaps:
            gap_lower = gap.lower()

            if gap_lower in SKILL_DEPENDENCIES:
                deps = SKILL_DEPENDENCIES[gap_lower]
                missing_deps = [d for d in deps if d not in current_skills_lower]

                for dep in missing_deps:
                    if dep not in learning_path:
                        learning_path.append(dep)

            if gap not in learning_path:
                learning_path.append(gap)

        return learning_path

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
        """Match resume to job description using BERT semantic skill matching.

        Scoring breakdown:
          - 60 %  Semantic skill match ratio (exact → BERT → dependency fallback)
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
        match_details = semantic_result["match_details"]

        combined_score = (text_similarity * 0.4) + (skill_match_ratio * 0.6)

        # 3. Job Title Match Bonus (+0.08)
        sections = self.extract_sections(resume_text)
        header_summary = (sections.get("header", "") + " " + sections.get("summary", "")).lower()
        title_match_bonus = 0.0
        if job_title:
            job_title_words = [w for w in re.findall(r'\b\w+\b', job_title.lower()) if len(w) > 2]
            if job_title_words and any(word in header_summary for word in job_title_words):
                title_match_bonus = 0.08
                combined_score += title_match_bonus

        # 4. Seniority Alignment Bonus (+0.05)
        seniority_levels = {
            "junior": ["junior", "jr", "entry", "fresher", "intern", "associate"],
            "mid": ["mid", "intermediate"],
            "senior": ["senior", "sr", "lead", "principal", "manager", "director", "head"]
        }
        resume_seniority = None
        job_seniority = None
        full_resume_lower = resume_text.lower()
        full_job_lower = (job_title + " " + job_description).lower()
        for level, keywords in seniority_levels.items():
            pattern = r'\b(' + '|'.join(keywords) + r')\b'
            if re.search(pattern, full_resume_lower):
                resume_seniority = level
            if re.search(pattern, full_job_lower):
                job_seniority = level
        seniority_bonus = 0.0
        if resume_seniority and job_seniority and resume_seniority == job_seniority:
            seniority_bonus = 0.05
            combined_score += seniority_bonus

        # 5. Irrelevant Match Penalty
        if skill_match_ratio == 0.0:
            combined_score *= 0.3

        # Clamp between 0.0 and 1.0
        combined_score = max(0.0, min(1.0, combined_score))

        return {
            "similarity_score": round(combined_score * 100, 2),
            "text_similarity": round(text_similarity * 100, 2),
            "skill_match_ratio": round(skill_match_ratio * 100, 2),
            "matched_skills": matched_skills,
            "missing_skills": missing_skills,
            "match_details": match_details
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

# shortcut: re-checks old resumes on every start; drop once all deployments have run it.
# Resumes read before "go"/"r" needed an unambiguous form may list them for "go-to-market" or "R&D".
try:
    for r in db["resumes"].find({"skills": {"$in": list(UNAMBIGUOUS_FORMS)}}, {"skills": 1, "extracted_text": 1}):
        text = nlp_pipeline.preprocess_text(nlp_pipeline.normalize_aliases(r.get("extracted_text") or ""))
        wrong = [k for k in UNAMBIGUOUS_FORMS if k in r["skills"] and not re.search(skill_pattern(k), text)]
        if wrong:
            db["resumes"].update_one({"_id": r["_id"]}, {"$pull": {"skills": {"$in": wrong}},
                                                         "$unset": {f"skill_strength.{k}": "" for k in wrong}})
except Exception as e:  # the DB is not reachable yet
    print(f"Warning: could not re-check old resume skills: {e}")


def read_resume_pdf(content: bytes) -> Tuple[str, str, List[str]]:
    """Saves an uploaded PDF and returns (file path, its text with aliases normalised, its skills)."""
    file_path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4()}.pdf")  # never the client's filename: it can contain "../"
    with open(file_path, "wb") as f:
        f.write(content)
    text = nlp_pipeline.normalize_aliases(nlp_pipeline.extract_text_from_pdf(file_path))
    return file_path, text, nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(text))
