# IntelliHire - Career Intelligence System

A full-stack, premium web application that uses advanced NLP and machine learning to analyze resumes, extract skills, identify skill gaps, and match candidates with job opportunities.

The interface is built with React and Framer Motion: staggered layout transitions, glassmorphic cards and animated dashboards.

## Features

### For Students/Users
- **Candidate Dashboard**: Upload resumes, review your skill profile and track applications.
- **Resume Upload & OCR Analysis**: Upload digital or scanned PDF resumes. Built-in EasyOCR rasterizes and extracts text from image-based PDFs automatically.
- **AI Resume Feedback**: Get section-by-section AI-powered critique and rewrite suggestions dynamically tailored to specific job descriptions using LLMs (Groq).
- **Dynamic Skills Ontology**: Skills are matched against an open skills list stored in MongoDB (about 350 skills, seeded by `backend/scripts/fetch_open_skills.py`), falling back to `backend/skills_config.json`.
- **Skill Strength & Gap Analysis**: Get proficiency scores based on experience context and pinpoint exact skills needed for your target jobs.
- **Personalized Learning Path**: Get recommended learning sequences built from a skill-dependency map.
- **Live Job Matching**: Find internships and jobs matched to your profile using deep AI similarity scoring.

### For Recruiters
- **Dynamic Recruiter Dashboard**: High-performance dashboard with animated, staggered statistic count-ups and seamless layout groups.
- **Job Posting & Management**: Create job listings via spring-animated modals with real-time backdrop blur effects.
- **AI Candidate Ranking**: Applicants are ranked by a blend of semantic text similarity (Sentence-Transformers) and a weighted match on the job's required skills.
- **Offline Resume Upload**: Upload a batch of PDF resumes straight into a job's candidate list.
- **Recruitment Pipeline**: Track, shortlist, and interact with candidate application statuses instantly via UI pipeline actions.

## Technology Stack

### Backend
- **FastAPI**: Modern, lightning-fast web framework
- **PyMongo**: NoSQL Database management with MongoDB
- **Groq API**: High-speed, advanced LLM integration for resume critique and rewriting
- **EasyOCR / PyMuPDF (fitz)**: Advanced optical character recognition and PDF rendering
- **Sentence-Transformers (BERT)**: Deep learning cosine similarity and embedding generation
- **pdfplumber**: High-speed digital PDF text extraction
- **NumPy**: Numeric helpers for scoring

### Frontend
- **React 18 & Vite**: Blazing-fast frontend and tooling
- **Framer Motion**: Enterprise-grade physics, springs, layout transitions, and stagger cascades
- **Axios**: Promised-based HTTP client
- **Lucide React**: Premium icon library

## Project Structure

```
intellihire/
├── backend/
│   ├── main.py              # FastAPI application with advanced NLP pipeline
│   ├── test_matching.py     # Scoring and auth tests
│   ├── uploads/             # Ephemeral uploaded resume storage
│   └── (MongoDB backend)    # Local or Atlas MongoDB Cluster
├── app/                     # React 18 Frontend
│   ├── src/
│   │   ├── App.jsx          # Main application routing
│   │   ├── index.css        # Core design tokens
│   │   ├── pages/           # Dashboard views (Recruiter, Candidate)
│   │   └── components/      # Reusable motion components (AnimatedStat, FloatingHint, etc)
│   └── package.json
├── docker-compose.yml       # Backend + nginx frontend (+ optional local MongoDB)
└── README.md
```

## Running the Application

### 1. Configuration
Create `backend/.env` (or a root `.env` for Docker Compose):

| Variable | Required | Purpose |
|---|---|---|
| `MONGO_URI` | no (defaults to `mongodb://localhost:27017`) | MongoDB connection string |
| `GROQ_API_KEY` | for AI feedback | Groq LLM access |
| `SECRET_KEY` | yes in production | Signs login tokens. Without it, a random key is used and everyone is logged out on restart. Generate one with `python -c "import secrets; print(secrets.token_hex(32))"` |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | no | Adds Adzuna to live job search; skipped when unset |

### 2. Start the Backend

Run it from `backend/`, because it loads `skills_config.json` from the working directory:

```bash
cd backend
uvicorn main:app --reload --port 8001
```

Run the tests from the same folder with `python -m pytest test_matching.py`.

### 3. Start the Frontend

```bash
cd app
npm install
npm run dev
```

The frontend will start on `http://localhost:5173`.

### Build for Production

```bash
cd app
npm run build
```

Or run the whole stack with Docker: `docker compose --profile local-db up --build` (frontend on port 80). In production, set `DOMAIN` in `.env` and put a Let's Encrypt certificate in `/etc/letsencrypt`; the frontend then serves HTTPS and redirects HTTP to it.

## NLP Pipeline & Logic

The system utilizes an enterprise-grade NLP matching pipeline:
1. **Extraction Pipeline**: Tries digital layer extraction (`pdfplumber`). If `< 50 chars` are found, dynamically falls back to rendering PDF images to array (`PyMuPDF`) and running Neural OCR (`EasyOCR`).
2. **Text Normalization**: Comprehensive alias resolution mapped across various software/business terminology.
3. **Semantic BERT Matching**: Matches job requirements to candidate skills via cosine similarity embeddings. Evaluates partial credit using domain-specific dependency mapping and explicit bidirectional semantic skill groups.
4. **Scoring Formula**: Final similarity scores calculate a blend of full-text semantic similarity, specific skill match ratios, Title Match bonuses, and Seniority Alignment heuristics.

## License

MIT License

## Author

[hsinha2004](https://github.com/hsinha2004/IntelliHire)
