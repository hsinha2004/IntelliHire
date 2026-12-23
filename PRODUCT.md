# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Candidates (primary):** final-year students and recent graduates, mostly in India, looking for internships and entry-level jobs. They often use a phone. The job: find out what their resume says about them, which skills they are missing for the jobs they want, and which openings are worth applying to, then keep track of those applications.
- **Recruiters (secondary):** post jobs, bulk-upload resumes, see applicants ranked against each job, and exchange messages with them.

## Product Purpose

IntelliHire reads a resume (including scanned PDFs), pulls out the skills, scores them against real job descriptions, and turns the gap into something actionable: a learning plan, tailored resume bullets, a mock interview, and a ranked list of live openings. Success for a candidate is a better-targeted application and a shorter list of skills to learn; for a recruiter, a ranked shortlist they can explain.

## Positioning

Matching is explained, not just scored: every score is built from named, required skills plus semantic similarity, so a candidate can see why a job ranks where it does and what would move it. The same skill model drives matching, gap analysis, the learning plan and the tracker's score history.

## Operating Context

- Live at a public URL as a portfolio project with real users (friends and a small number of others). Real data, real accounts.
- Candidate flow: upload resume → see extracted skills and strengths → compare against a job description or live jobs → save jobs to the tracker (Saved → Applied → Interview → Offer → Rejected) → tailor resume / mock interview per job → learning plan for the most-wanted missing skills.
- Live jobs come from Himalayas and Jobicy (and Adzuna once its keys are set on the server; then name it on the landing and privacy pages), searched one strong resume skill at a time, filtered by job market (India, US, UK, Australia, Canada) and fresher roles.
- Optional weekly job email (double opt-in).
- Recruiters get one summary email on the schedule they choose, never one per applicant: a popular job would flood their inbox.
- Messages between a recruiter and an applicant live on the site. The recruiter writes first; an email only tells the candidate about it, and the answer is typed in the tracker.

## Capabilities and Constraints

- Stack: React 18 + Vite, Framer Motion, lucide-react icons, plain CSS (no Tailwind/component library); FastAPI + MongoDB backend; AI via Google Gemini free tier (rate-limited, can fail or be slow).
- AI features can be unavailable or slow; every AI surface needs loading, quota and failure states.
- Terminology in use: match score, skill strength, skill gaps, learning plan, tracker, tailoring, mock interview, live jobs.

## Brand Commitments

- Name: IntelliHire. Logo: `app/public/logo.png` (also `app/src/assets/logo.png`).
- No other binding visual commitments confirmed.

## Evidence on Hand

- No testimonials, customer logos, usage numbers or benchmarks exist. Do not invent any.
- Real job-board sources (Himalayas, Jobicy) are factual and may be named.

## Product Principles

1. Explain every number: a score always shows what it is made of and what would change it.
2. Next step over overview: each screen should make the candidate's next useful action obvious.
3. Honest under failure: AI and job-board outages are normal; say what happened and what still works.
4. Phone-first for candidates: the core loop (upload, see gaps, check jobs, update tracker) must work one-handed on a small screen.

## Accessibility & Inclusion

WCAG 2.2 AA. Keyboard-operable throughout (the resume upload and dialogs were fixed for this on 2026-12-15). Respect reduced motion.
