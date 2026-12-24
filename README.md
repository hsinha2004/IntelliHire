# IntelliHire - Career Intelligence System

A web app that reads a resume, finds its skills, ranks jobs against it, shows the skills to learn next, and lets recruiters rank applicants. A free student project.

## Features

### For candidates
- **Resume upload**: digital or scanned PDFs. The first 5 pages are read; scanned pages go through EasyOCR (first 2). Older uploads stay, and any of them can be made the one scores use.
- **Skills**: found by matching the resume text against the skill list in `backend/skills_config.json`, with a strength score for each.
- **Job matches**: jobs posted on IntelliHire, ranked by a score made of how close the whole resume reads to the job description with Sentence-Transformers (60), skills matched (40), and small bonuses for a job-title word and the same seniority. Soft skills count only when the job names no technical one, a recruiter's must-have skills count double, and fewer years of experience than the job asks for costs up to 15 points.
- **Jobs from other sites**: Himalayas, Jobicy and (with keys) Adzuna, searched with the resume's top skills and ranked the same way.
- **Skill gaps and learning plan**: the skills your tracked jobs ask for most, each with a short study plan from Gemini. "Mark as learned" counts the skill in your scores, except for jobs already applied to here: their recruiter sees the resume you sent.
- **AI resume feedback** (Gemini): section-by-section critique and rewrites, optionally for one job.
- **Application tracker**: Saved → Applied → Interview → Offer → Rejected, with a match score and its history per job, per-job resume tailoring and a cover letter (Gemini), and a 5-question practice interview with feedback. Interview dates export to any calendar (.ics) and bring a reminder email the day before, and jobs with no news for a week suggest a follow-up message.
- **Messages**: answer a recruiter who wrote to you, in the tracker. Neither side sees the other's email address.
- **What a new resume changed**: after an upload, how each tracked job's score moved.
- **GitHub evidence**: link a GitHub username and the languages and topics of your own public repos add to skill strength.
- **Weekly job email** (double opt-in, with follow-up reminders) and **password reset by email**, when SMTP is configured.
- **Installable** on phones from the browser (web app manifest).

### For recruiters
- **Job postings** (after the site owner approves the account with `ops/approve-recruiter.sh`). Close a job to stop new applications and keep its applicants, reopen it, or delete it. Mark the skills it cannot do without as must-haves.
- **Ranked applicants** with the same score candidates see, its breakdown, matched and missing skills, and the CV. Text nobody can see in a CV (white on white, tiny, covered or off the page) does not count.
- **Pipeline**: shortlist, accept or reject, one at a time or in bulk, with Undo before the candidate is emailed; the candidate's tracker follows. Counts per status, and how long each pending applicant has waited.
- **Screening**: filter by skill, minimum match or every must-have skill, hide names and file names while ranking, keep private notes per applicant, export the list as CSV.
- **Messages**: write to one applicant or to everyone ticked; they get it by email and answer on the site.
- **Summary email**: new applicants, unread replies and people still waiting, for every job in one email: Mondays and Thursdays, every day, every Monday, every two weeks or never. There is no email per applicant.
- **CV upload**: add CVs of people who agreed to share them, PDFs up to 10 MB each, and delete any of them again.

## Technology Stack

### Backend
- **FastAPI** and **PyMongo** (MongoDB Atlas in production)
- **Google Gemini API** (`gemini-3.5-flash-lite`, free tier: about 500 requests a day for the whole project)
- **PyMuPDF** and **EasyOCR** for reading PDFs
- **Sentence-Transformers** (`all-MiniLM-L6-v2`) for text similarity

### Frontend
- **React 18** and **Vite**, **React Router**, **Axios**, **Framer Motion** for small transitions, **Lucide** icons

## Project Structure

```
intellihire/
├── backend/
│   ├── main.py              # Wires the route modules under /api
│   ├── core.py              # DB, auth, AI quota, Gemini and email helpers
│   ├── nlp.py               # Skill extraction and matching pipeline
│   ├── pdf_text.py          # Reads one PDF in its own process, with a memory limit
│   ├── routes/              # auth, resumes, jobs, live_jobs, applications, learning, digest
│   ├── scripts/             # Run by hand on the server: recheck_skill, learn_weights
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
│   │   └── components/      # Shared parts: tracker, learning plan, board, notices
│   └── package.json
├── training/ranking.py      # Measures the score on labelled pairs, fine-tunes the sentence model (not on the server)
├── docker-compose.yml       # Backend + nginx frontend (+ optional local MongoDB)
├── ops/                     # deploy.sh, backup.sh, weekly-email.sh, duckdns.sh, approve-recruiter.sh for the server
├── .github/workflows/       # CI on every push, backup uptime check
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
| `AI_IP_DAILY_LIMIT` | no (defaults to 100) | The same per network per day; raise it for a demo on one Wi-Fi |
| `APP_URL` | for password reset | Public site URL used in reset emails, e.g. `https://intellihire-app.duckdns.org` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | for password reset | Any SMTP provider with STARTTLS (port 587), e.g. Brevo's free tier. Without them, "Forgot password" says it is not set up |
| `OWNER_EMAIL` | no | Gets an email right away when a backup fails, and a weekly summary when the job email runs: emails sent, and failed calls to Gemini, job boards, GitHub and email over the last 7 days |
| `GOOGLE_CLIENT_ID` | for Google sign-in | OAuth client ID (type Web application) from Google Cloud Console, with the site's URL as an Authorized JavaScript origin. Without it, the Google button is hidden |

### 2. Start the Backend

Run it from `backend/`, because it loads `skills_config.json` from the working directory:

```bash
cd backend
uvicorn main:app --reload --port 8001
```

Run the tests from the same folder with `python -m pytest`. `test_api.py` needs MongoDB on `localhost:27017` (for example `docker run -d -p 27017:27017 mongo:7`) and is skipped without it.

The browser smoke tests (`app/e2e/`) need the API running on port 8001 with a candidate account `e2e@test.dev` and an approved recruiter account `e2e.rec@test.dev`, both with the password `secret123` (the `e2e` job in `.github/workflows/ci.yml` shows how to make them); then run `npm run e2e` from `app/` (first time: `npx playwright install chromium`). CI's `e2e` job does all of this.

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

- **Deploy:** on the server, `~/IntelliHire/ops/deploy.sh` pulls `main` and builds it. A new backend starts next to the old one and takes over once it answers, so visitors see no gap; if it never answers, the script removes it, the old one keeps running and the deploy fails. Only nginx restarts, for a second or two.
- **Backups:** `ops/backup.sh` writes `~/backups/intellihire-<date>.tar.gz` (MongoDB collections as BSON plus uploaded PDFs) and keeps the newest 7. Set `BACKUP_S3_URI=s3://<bucket>/backups` in `.env` to also copy each one off the server (needs the `aws` CLI, `sudo snap install aws-cli --classic`, and an instance role with only `s3:PutObject` on that bucket). Give the bucket a lifecycle rule that expires files after 6 days: the privacy page promises that backups are gone within 7. When a backup fails, `OWNER_EMAIL` gets an email right away; a backup that never starts (server off, cron line missing) sends nothing. First make the folder (`mkdir -p ~/backups`), or no cron line on this page can write its log and none runs. Run it nightly from root's crontab: `30 2 * * * /home/ubuntu/IntelliHire/ops/backup.sh >> /home/ubuntu/backups/backup.log 2>&1`.
- **Daily emails:** the same script with `daily` sends interview reminders to candidates, and to approved recruiters the summary of their jobs on the days each one chose (Mondays and Thursdays unless changed), only when there is something to say. Root's crontab, every day 03:00 UTC: `0 3 * * * /home/ubuntu/IntelliHire/ops/weekly-email.sh daily >> /home/ubuntu/backups/weekly-email.log 2>&1`.
- **Weekly email:** `ops/weekly-email.sh` asks the running backend to email opted-in candidates (it needs the `SMTP_*` settings). Root's crontab, Mondays 03:30 UTC: `30 3 * * 1 /home/ubuntu/IntelliHire/ops/weekly-email.sh >> /home/ubuntu/backups/weekly-email.log 2>&1`. The endpoint only answers requests from inside the container.
- **Recruiter approval:** a new recruiter can't post jobs or see applicants (so nobody can sign up to collect CVs) until you run `ops/approve-recruiter.sh their@email.com` on the server. Without an email it lists the recruiters waiting, and `ops/approve-recruiter.sh their@email.com withdraw` takes the approval back.
- **DuckDNS:** `ops/duckdns.sh` keeps the domain pointed at the server when AWS changes its IP. Put the token in `~/.duckdns-token` (`chmod 600`), then add to ubuntu's crontab: `*/5 * * * * /home/ubuntu/IntelliHire/ops/duckdns.sh >> /home/ubuntu/backups/duckdns.log 2>&1`.
- **HTTPS certificate:** Let's Encrypt, renewed by the host's `certbot.timer` in standalone mode. The frontend container holds port 80, so the certificate was issued with hooks that stop it during a renewal and start it after (which also loads the new certificate): `sudo certbot certonly --standalone -d $DOMAIN --pre-hook "docker compose -f /home/ubuntu/IntelliHire/docker-compose.yml stop frontend" --post-hook "docker compose -f /home/ubuntu/IntelliHire/docker-compose.yml start frontend"`. On a new server, issue it the same way; `sudo certbot renew --dry-run` checks it (the site is down for a few seconds).
- **Uploads:** each network may upload 50 resumes a day, and at most 3 scanned (image-only) CVs wait for OCR at once; past that the upload is refused with "try again in a minute", so a burst cannot hold every API thread. Each PDF is opened by `pdf_text.py` in a separate process with at most 384 MB and 20 seconds, so a file built to unpack to gigabytes fails alone; the OCR of scanned pages runs in the API itself.
- **Keys:** `.env` is in no backup, because it holds every secret. Keep a copy in a password manager; without it a new server cannot reach the database.
- **Restore:** `tar xzf intellihire-<date>.tar.gz`, then `mongorestore --uri "$MONGO_URI" dump/` and copy `uploads/` into the backend's uploads volume. Then restart the backend (`sudo docker compose restart backend`): it creates the database indexes when it starts, and a restored database has none.
- **Rate limits:** nginx allows 10 auth requests/min (bursts of 30), 30 AI requests/min (feedback, tailoring, interview, study plans) and 10 API requests/s per IP; extra requests get HTTP 429.
- **Uptime:** use a free outside monitor (such as UptimeRobot or Better Stack) on `https://<your-domain>/api/`, looking for the word `IntelliHire`. The `uptime` GitHub workflow is only a backup: GitHub often skips scheduled runs, and in one week the longest gap was 17 hours. It also pauses scheduled workflows after 60 days without commits.

## NLP Pipeline & Logic

1. **Reading**: takes the text a person can see (`PyMuPDF`, in `pdf_text.py`). A page with fewer than 50 characters is read as an image (`EasyOCR`).
2. **Skills**: a reviewed list in `skills_config.json`, not a model, decides which skills a text names. It holds other spellings ("k8s"), forms that make an everyday word a skill ("golang", not "go"), and what does not count: "no experience in Java", the employer in "intern at Salesforce", or the fields of study in "a degree in statistics or a related field".
3. **Skill matching**: the skill itself counts in full; one of the same group (`SEMANTIC_SKILL_GROUPS`, such as Git and GitHub) or a prerequisite (`SKILL_DEPENDENCIES`) in part.
4. **Score**: skills matched and closeness in meaning, then small adjustments for job title, seniority and years. How much each counts is in `WEIGHTS` in `nlp.py`; the recruiter sees the points of every part.

**After changing a skill rule**, raise `SCORE_VERSION` and `CACHE_VERSION`, deploy, and run `sudo docker exec intellihire-backend-1 python -m scripts.recheck_skill < /dev/null` on the server, so stored resumes are read again.

**Learning from recruiters**: `sudo docker exec intellihire-backend-1 python -m scripts.learn_weights < /dev/null` works out from shortlisted and rejected applicants how much each part of the score should count. It needs 200 decisions on 20 jobs by 5 recruiters, made after the privacy page announced this, and says so until then. It only prints a proposal; a person decides whether to use it.

## License

MIT License

## Author

[hsinha2004](https://github.com/hsinha2004/IntelliHire)
