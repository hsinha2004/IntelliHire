# IntelliHire - Career Intelligence System

A full-stack, premium web application that uses advanced NLP and machine learning to analyze resumes, extract skills, identify skill gaps, and match candidates with job opportunities.

The interface is built with React and Framer Motion: staggered layout transitions, glassmorphic cards and animated dashboards.

## Features

### For Students/Users
- **Candidate Dashboard**: Upload resumes, review your skill profile and track applications.
- **Resume Upload & OCR Analysis**: Upload digital or scanned PDF resumes. Built-in EasyOCR rasterizes and extracts text from image-based PDFs automatically.
- **AI Resume Feedback**: Get section-by-section AI-powered critique and rewrite suggestions dynamically tailored to specific job descriptions using LLMs (Google Gemini).
- **Dynamic Skills Ontology**: Skills are matched against an open skills list stored in MongoDB (about 350 skills, seeded by `backend/scripts/fetch_open_skills.py`), falling back to `backend/skills_config.json`.
- **Skill Strength & Gap Analysis**: Get proficiency scores based on experience context and pinpoint exact skills needed for your target jobs.
- **Personalized Learning Path**: Get recommended learning sequences built from a skill-dependency map.
- **Live Job Matching**: Find internships and jobs matched to your profile using deep AI similarity scoring.
- **Application Tracker**: A Saved → Applied → Interview → Offer → Rejected board. Save live jobs or paste any job; each gets a match score, and the score history is charted as you update your resume.
- **Per-job Tailoring**: One click rewrites your resume bullets and drafts a cover letter for a tracked job (Gemini). The last 5 versions are kept.
- **Mock Interview**: Five AI questions per tracked job, built from the job and your skill gaps, with feedback and a stronger sample answer for each written answer.
- **Learning Plan**: The skills your tracked jobs want most, each with a free study plan and a weekend project. "Mark as learned" counts the skill in your match scores.
- **Weekly Job Email** (double opt-in: a confirmation link is emailed first): every Monday, new live jobs ranked against your resume, with one-click unsubscribe.
- **Password Reset by Email**: One-hour, single-use links; resetting signs out every other session.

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
- **Google Gemini API** (`gemini-3.5-flash-lite`, free tier: 500 requests a day): LLM for resume critique, rewriting, interviews and study plans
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
│   ├── main.py              # Wires the route modules under /api
│   ├── core.py              # DB, auth, AI quota, Gemini and email helpers
│   ├── nlp.py               # Skill extraction and matching pipeline
│   ├── routes/              # auth, resumes, jobs, live_jobs, applications, learning, digest
│   ├── backup.py            # Streams a DB + uploads backup as tar.gz
│   ├── test_matching.py     # Scoring and auth tests
│   ├── test_api.py          # Tracker, tailoring and password reset tests (needs MongoDB)
│   ├── uploads/             # Uploaded resumes (a Docker volume in production)
│   └── (MongoDB backend)    # Local or Atlas MongoDB Cluster
├── app/                     # React 18 Frontend
│   ├── src/
│   │   ├── App.jsx          # Main application routing
│   │   ├── index.css        # Core design tokens
│   │   ├── pages/           # Dashboard views (Recruiter, Candidate)
│   │   └── components/      # Reusable motion components (AnimatedStat, FloatingHint, etc)
│   └── package.json
├── docker-compose.yml       # Backend + nginx frontend (+ optional local MongoDB)
├── ops/                     # deploy.sh, backup.sh, weekly-email.sh, duckdns.sh, approve-recruiter.sh for the server
├── .github/workflows/       # CI on every push, uptime check every 30 min
└── README.md
```

## Running the Application

### 1. Configuration
Create `backend/.env` (or a root `.env` for Docker Compose):

| Variable | Required | Purpose |
|---|---|---|
| `MONGO_URI` | no (defaults to `mongodb://localhost:27017`) | MongoDB connection string |
| `GEMINI_API_KEY` | for AI features | Google Gemini key from aistudio.google.com |
| `SECRET_KEY` | yes in production | Signs login tokens. Without it, a random key is used and everyone is logged out on restart. Generate one with `python -c "import secrets; print(secrets.token_hex(32))"` |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | no | Adds Adzuna to live job search; skipped when unset |
| `MONGO_DB` | no (defaults to `intellihire`) | Database name; tests use `intellihire_test` |
| `AI_DAILY_LIMIT` | no (defaults to 30) | AI feedback/tailoring calls per user per day |
| `APP_URL` | for password reset | Public site URL used in reset emails, e.g. `https://intellihire-app.duckdns.org` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | for password reset | Any SMTP provider with STARTTLS (port 587), e.g. Brevo's free tier. Without them, "Forgot password" says it is not set up |
| `GOOGLE_CLIENT_ID` | for Google sign-in | OAuth client ID (type Web application) from Google Cloud Console, with the site's URL as an Authorized JavaScript origin. Without it, the Google button is hidden |

### 2. Start the Backend

Run it from `backend/`, because it loads `skills_config.json` from the working directory:

```bash
cd backend
uvicorn main:app --reload --port 8001
```

Run the tests from the same folder with `python -m pytest`. `test_api.py` needs MongoDB on `localhost:27017` (for example `docker run -d -p 27017:27017 mongo:7`) and is skipped without it.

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

### Server operations

- **Deploy:** on the server, `~/IntelliHire/ops/deploy.sh` pulls `main`, rebuilds and restarts the containers.
- **Backups:** `ops/backup.sh` writes `~/backups/intellihire-<date>.tar.gz` (MongoDB collections as BSON plus uploaded PDFs) and keeps the newest 7. Set `BACKUP_S3_URI=s3://<bucket>/backups` in `.env` to also copy each one off the server (needs the `aws` CLI and an instance role that may write there). Run it nightly from root's crontab: `30 2 * * * /home/ubuntu/IntelliHire/ops/backup.sh >> /home/ubuntu/backups/backup.log 2>&1`.
- **Weekly email:** `ops/weekly-email.sh` asks the running backend to email opted-in candidates (it needs the `SMTP_*` settings). Root's crontab, Mondays 03:30 UTC: `30 3 * * 1 /home/ubuntu/IntelliHire/ops/weekly-email.sh >> /home/ubuntu/backups/weekly-email.log 2>&1`. The endpoint only answers requests from inside the container.
- **Recruiter approval:** a new recruiter's jobs stay hidden from candidates (so nobody can sign up to collect CVs) until you run `ops/approve-recruiter.sh their@email.com` on the server. Without an email it lists the recruiters waiting.
- **DuckDNS:** `ops/duckdns.sh` keeps the domain pointed at the server when AWS changes its IP. Put the token in `~/.duckdns-token` (`chmod 600`), then add to ubuntu's crontab: `*/5 * * * * /home/ubuntu/IntelliHire/ops/duckdns.sh >> /home/ubuntu/backups/duckdns.log 2>&1`.
- **Restore:** `tar xzf intellihire-<date>.tar.gz`, then `mongorestore --uri "$MONGO_URI" dump/` and copy `uploads/` into the backend's uploads volume.
- **Rate limits:** nginx allows 10 auth requests/min (bursts of 30), 30 AI requests/min (feedback, tailoring, interview, study plans) and 10 API requests/s per IP; extra requests get HTTP 429.
- **Uptime:** the `uptime` GitHub workflow checks the site every 30 minutes and fails (emailing the repo owner) when it is down. GitHub pauses scheduled workflows after 60 days without commits.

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
