---
name: IntelliHire
description: Explained job matching for students and freshers; the dashboards are a concourse and every list is a departure board.
colors:
  ground: "#ECEDEA"
  panel: "#FFFFFF"
  line: "#D4D6D2"
  steel: "#8E9399"
  steel-dark: "#5B5E63"
  ink: "#121212"
  ink-2: "#3A3D40"
  muted: "#5F6368"
  amber: "#F2A900"
  amber-ink: "#7A5200"
  red: "#B3261E"
  green-ink: "#1E6B34"
  board: "#121212"
  cell: "#1E1E1E"
  letter: "#F4F4F0"
  letter-dim: "#A9ABA6"
  board-red: "#FF7A6E"
  board-green: "#8FDA99"
typography:
  title:
    fontFamily: "Barlow, Segoe UI, sans-serif"
    fontSize: "28px"
    fontWeight: 700
    lineHeight: 1.15
  body:
    fontFamily: "Barlow, Segoe UI, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.55
  tab:
    fontFamily: "Barlow Condensed, Arial Narrow, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    letterSpacing: "0.06em"
  board-cell:
    fontFamily: "Barlow Condensed, Arial Narrow, sans-serif"
    fontSize: "18px"
    fontWeight: 600
    letterSpacing: "0.03em"
  board-label:
    fontFamily: "Barlow Condensed, Arial Narrow, sans-serif"
    fontSize: "13px"
    fontWeight: 600
    letterSpacing: "0.12em"
rounded:
  cell: "2px"
  board-button: "5px"
  md: "6px"
  lg: "8px"
  xl: "10px"
spacing:
  board-frame: "8px"
  cell-x: "12px"
  panel: "20px 24px"
  main-max: "1280px"
components:
  board-button:
    backgroundColor: "#1F2021"
    textColor: "{colors.letter}"
    rounded: "{rounded.board-button}"
    padding: "8px 12px"
  board-button-go:
    backgroundColor: "{colors.letter}"
    textColor: "{colors.ink}"
    rounded: "{rounded.board-button}"
    padding: "8px 12px"
  board-button-warn:
    backgroundColor: "#1F2021"
    textColor: "{colors.board-red}"
    rounded: "{rounded.board-button}"
  panel:
    backgroundColor: "{colors.panel}"
    rounded: "{rounded.xl}"
    padding: "20px 24px"
  tab-selected:
    textColor: "{colors.ink}"
    typography: "{typography.tab}"
---

# Design System: IntelliHire

Scope: every page. `ThemeProvider` (in `components/Concourse.jsx`) wraps the whole app in one `.cc` root that carries the theme; the styles live in `app/src/concourse.css`. The landing page is a Persuade surface in the same world. The sign-in, register and password-reset pages and the dashboards are Operate surfaces.

## Overview

**Jobs are departures.** A student checks the dashboard the way a traveller checks a station board: what's leaving, how good a fit, what's still missing. The shell is a bright, plain concourse: grey-white ground, white panels, a white header. Every ranked list (best matches, job matches, live jobs, the tracker, postings, candidates) is a dark split-flap departure board set in a steel frame.

This is an Operate surface. The world lends type, palette, density and one signature move, the flap. Navigation, forms, selects and dialogs stay ordinary web controls. Boards are real `<table>`s with captions and `scope="col"` headers.

Key characteristics:
- A light concourse shell with dark boards; nothing else in the shell is dark.
- Condensed caps for anything a board would print (role names, statuses, column labels, tabs). Sentence-case Barlow for everything people read.
- Amber marks what is live or in progress, and nothing else.

## Colors

### Primary
- **Ink** `#121212`: titles, primary buttons on light ground, the board surface.
- **Amber** `#F2A900`: the selected-tab underline, board captions and column labels, the "New" lamp, interview and shortlisted statuses. On light ground, amber used as text becomes **Amber Ink** `#7A5200`.

### Neutral
- **Ground** `#ECEDEA` is the page; **Panel** `#FFFFFF` holds forms and figures; **Line** `#D4D6D2` divides them.
- **Steel** `#8E9399` → `#5B5E63` makes up the board frame (an `#A2A6AB → #868A90` gradient).
- **Letter** `#F4F4F0` is board text; **Letter Dim** `#A9ABA6` is secondary board text.

### Score and status tones (board only)
`board-green #8FDA99` for scores of 75 and above and for offers, `letter` for 50–74, `board-red #FF7A6E` below 50 and for rejections. Off the board, `green-ink #1E6B34` and `red #B3261E` carry the same meaning.

### Dark mode
A sun/moon button in the header (`.cc-theme`, `aria-pressed`) switches `data-theme` on `.cc` between `light` and `dark`. The choice is saved in `localStorage["cc-theme"]`; a first visit follows `prefers-color-scheme`. Dark mode overrides tokens only, never component rules. The concourse turns dark (ground `#141516`, panel `#1D1E20`, line `#303236`, ink `#F4F4F0`, muted `#A0A39F`, red `#FF8A7F`, green `#8FDA99`). The boards stay as they are, a shade deeper (`#0B0B0B`), and the steel frame darkens to `#4C5055 → #383B3F`. Text on primary fills uses `--text-inverse` and tints use the `--cc-tint-*` tokens, so both flip with the theme. Shadows stay black. In dark mode the logo sits on a small light disc.

### Named Rules
- **The amber rule.** Amber means live: the current tab, a new posting, an interview, a shortlist. Primary buttons on the board are Letter-on-Ink, not amber, so amber never competes with a status.
- **Legacy remap.** Shared components (LearningPlan, ResumeFeedback, WeeklyEmailToggle, Notice) read the old `--primary`, `--bg-*`, `--text-*` and `--border-*` tokens; `.cc` remaps those into this palette. Restyle through the tokens, not with per-component hex values.

## Typography

- **Barlow** (400/500/600/700) carries body text, titles, buttons and forms. Body is 16px; the page title is 28px bold and a part's title 22px (both 22px on phones).
- **Barlow Condensed** (500/600/700), always uppercase and letter-spaced, is reserved for what a board would print: tabs (16px, 0.06em), board cells (18px, 0.03em), and board captions and column labels (13px, 0.12–0.14em, amber).
- Numbers on boards use tabular figures.

### Named Rules
- **Condensed is for the board.** Paragraphs, help text and form labels are never condensed.

## Layout

- `.cc-main` caps at 1280px. Each tab opens with a **title row** (`.cc-title`: h1 and one line of context on the left, actions on the right). Under it comes a board or a stack of panels.
- The Overview tab shows the best-matches board, then two rows of a two-column grid (`.cc-grid-2`): a figure strip (`.cc-figures`) with "Learn next", and "Your applications" with "Strongest skills".
- **Phones (≤760px):** brand, account name, theme and sign out share one row, where a long name is cut with "…". The tab strip moves to its own row and scrolls sideways, with the selected tab kept in view. Board columns marked `.opt` hide. Icon-only board buttons keep an `aria-label`. On the recruiter candidate board, row actions move from the row into the expanded detail. A board may scroll inside its frame, but the page must never scroll sideways.

### Public pages
- **Header** (`.cc-nav`): white panel bar, 64px tall (56px on phones). It holds the brand, condensed-caps links (the active one gets an amber underline), a "Create account" primary button and the theme toggle. On phones the links fold into a menu button.
- **Landing**: the hero pairs the headline with a static *example* departure board, captioned as an example. The scroll scene shows a 3D resume being read: an amber scan beam, then the skills lift out, and each matched one turns into the same green-on-black tag it becomes on the match card (a small board). The scene is pinned at its content's height (`--pin`), never a full screen, so no empty screen sits around it. Under 960px the three step names stay in a row and the text below swaps to the step being shown. Below the scene, features are split by who they serve, with an example applicants board for recruiters.
- **Auth pages** share `authStyles` (in `pages/Login.jsx`): a 460px panel headed by a board band. That band is the page's `h1`, with the title flipping in from blank.

## Motion
- **Signature:** the flap (below).
- **Tabs:** the panel fades out (−6px), then the next fades in (+10px), at 200ms with `cubic-bezier(0.16, 1, 0.3, 1)`. The amber underline slides between tabs as a shared layout element.
- **Boards:** rows ease in from the left, staggered 35ms, capped at about 250ms. Panels rise 8px. Strength bars grow from the left. Overview figures flip as data arrives.
- **Feedback:** hover and colour changes take 150ms, buttons press to 0.97, and a theme switch cross-fades surfaces over 250ms. Dialogs rise 12px and fade in.
- **Landing:** the hero rises in once; the scroll scene is scrubbed by scroll.
- **Reduced motion:** Framer's `MotionConfig reducedMotion="user"` drops transforms, and a CSS media query removes every animation and transition inside `.cc`. The scroll scene is not pinned: it shows its finished state with all three explanations.

## Elevation & Depth

Flat. Panels have a 1px line and no shadow. The only depth is the board's steel frame and the faint split line through each flap cell. Dialogs sit on a dark overlay.

## Shapes

Small, firm radii: 2px for flap cells, 5px for board buttons, 6–8px for controls, 10px for panels and board frames. The only pill is the score label in the AI feedback (`.rf-tag`).

## Components

### Departure board (signature)
`.board-frame > .board-scroll > table.board`. The caption is the board's name ("Best matches", "7 openings · himalayas, jobicy"). The role cell is a `.rowlink` button with `aria-expanded`, which opens a `.detail` row of matched (`.btag.have`) and missing (`.btag.need`) skills plus actions. Empty, loading and error states render as a single `.empty` row inside the board, so the board never disappears.

### Flap
`<Flap value cells? />` in `components/Concourse.jsx`. When a value changes, its characters cascade left to right through random glyphs, 45 ms per character. Under reduced motion the value appears at once. The true value sits in an sr-only span and the animated glyphs are `aria-hidden`. `cells` draws each character in its own split tile, used for statuses; on phones the tiles drop to plain letters.

### Buttons
- On light ground, use the shared `.btn` classes (ink primary, ghost secondary).
- On the board, use `.bbtn` (dark), `.bbtn.go` (Letter-on-Ink primary) and `.bbtn.warn` (red text). Labels sit in `.lbl` so phones can hide them; any button whose label can hide needs an `aria-label`.

### Tabs
`DashShell` renders a proper tablist: roving tabindex, Left and Right arrow keys, a 3px amber underline on the selected tab. A disabled tab carries a `title` that explains why (for example "Upload a resume first").

### Panels, fields, dialogs
- `.cc-panel` is a white panel with a 10px radius and 20/24px padding.
- `.cc-field` stacks a label over its control.
- `.cc-seg` is a segmented filter that uses `aria-pressed`.
- `.msgs` (`components/Messages.jsx`) is a conversation, the same on the dark board and in the tracker's dialog. The reader's own messages carry the amber edge, the other side's a grey one. The draft stays with the parent, so closing a row keeps it.
- Skills a recruiter marks as must-have are `.ltag` buttons with `aria-pressed`, filled with ink when on. On the board the tag says "(must-have)".
- Dialogs (`.cc-modal`) use `role="dialog"` and `aria-modal`. Focus goes in on open and Tab stays inside (`lib/dialog.js`). Escape and an overlay click close the dialog, after asking when typed text would be lost, and focus returns to whatever opened it.

### Emails
All emails share one layout (`email_html` in `backend/core.py`), written as plain text and turned into HTML. An email reads as a letter: left-aligned on white, no card, no coloured bar, no heading that repeats the subject. An email about jobs has one departure board (`board_row`) with the job, the place and its status in the board's colours; the button next to a board is only outlined. Words other people wrote sit in a grey block (`> ` lines). The text says what happened and what comes next, without praise or exclamation marks.

## Do's and Don'ts

### Do:
- Put any ranked list on a board, with a caption, headers and an in-board empty state.
- Say why a match scored what it did: matched and missing skills sit one click away on every row.
- Keep amber for live states.
- Check every board at 390px: page width must equal viewport width. Check both themes.

### Don't:
- Don't use amber as a button fill or as decoration.
- Don't use condensed caps for sentences or help text.
- Don't add shadows, gradients or glass to panels; the steel frame is the only ornament.
- Don't hide a button's text label without giving the button an `aria-label`.
- Don't hard-code a light-surface colour (`white`, `#fff`, `rgba(0,0,0,…)` text). Use a token, or dark mode breaks.
- Don't add decorative loops (floating icons, pulsing glows). Motion answers something that happened: a tab changed, data arrived, a value updated.
- Don't animate layout properties (width, height, top); use transform and opacity.
- Don't put a small label (kicker) above a heading; the heading stands alone.
- Don't fade text to show "inactive": at 50% opacity muted text drops below 4.5:1. Mark state with a bar, weight or tint.
- Don't style a component's insides with a descendant selector (`.cc-figure span` also hit `Flap`'s spans); use `>`.
