---
version: 1
slug: "app-src-pages-candidatedashboard-jsx"
primary_target: "app/src/pages/CandidateDashboard.jsx"
related_targets: ["app/src/pages/RecruiterDashboard.jsx"]
---

## Scope

Candidate and Recruiter dashboards (`/candidate`, `/recruiter`) and the components they render. Mode: Operate. Landing, login and register are out of scope and keep their current look.

Audience: students and freshers (mostly India) tracking internships and entry-level jobs, often on a phone; recruiters ranking applicants. Task: see where you stand against jobs, act on gaps, keep applications moving.

## Direction contract

THESIS: Jobs are departures. Every list of jobs or candidates (job matches, live jobs, tracker, recruiter postings and applicants) is a departure board: rows are entities ranked by match, columns never move, and a status flips letter by letter when it changes. It refuses the category default of white cards, a stat row and pastel pills.

OWN-WORLD: Light concourse shell (#ECEDEA ground, white panels, steel #8E9399 rules) and a dark board (#121212 flaps, #F4F4F0 letters, brushed-steel #8E9399 frame). Barlow for UI text, Barlow Condensed caps for board cells, tab labels and figures. Amber #F2A900 is reserved for live and in-progress states (active tab rule, Interview, lamps); red #C0392B for rejected or failing; green #7FD08A for strong matches on the board. Buttons, inputs and tabs are standard web controls in this palette.

STORY: A candidate opens the dashboard, reads their board (which jobs match, which moved), opens a row to see the skills behind its score, updates a status and watches it flip, then goes to Skills or Learn to close a gap. A recruiter reads applicants ranked on a board per job and shortlists.

FIRST VIEWPORT: White header with brand, dashboard tabs (amber underline on the active one) and sign-out. Under it, a title row with filters on the right. Then the board panel full width: Match, Role, Company, City, Posted, Status columns, about 6 rows visible. Below, three figure panels. The primary action (upload resume / post job) sits in the title row.

FORM: Challenger "Concourse Board" (catalog signals-instruments-split-flap-concourse), chosen over the assigned roll (position 6, Readiness Bulletin) on the decision page. seed:c26be5f84438ed56

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Signature move

Status cells are flap cells: on change, characters cascade one at a time (about 40 ms each); under reduced motion the new value appears at once. The board stays a semantic table.

## Unresolved

- Phone layout of the board: priority columns (Match, Role, Status) stay; the rest fold under the role.
