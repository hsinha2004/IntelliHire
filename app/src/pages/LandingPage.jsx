import React, { useRef } from "react";
import { Link } from "react-router-dom";
import { motion, useScroll, useTransform, useSpring, useMotionTemplate, useMotionValue, useReducedMotion } from "framer-motion";
import { Flap, scoreTone } from "../components/Concourse";

/* Landing page in the Concourse world: the hero is an example departure board, the scroll scene shows the
   matching, and every surface reads theme tokens so dark mode holds. */
const css = `
  .lp { overflow-x: clip; }
  .lp-wrap { max-width: 1200px; margin: 0 auto; padding: 0 40px; }
  .lp-hero { display: grid; grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr); gap: 56px; align-items: center; padding-top: 88px; padding-bottom: 24px; }
  .lp-hero h1 { font-size: clamp(2.6rem, 5vw, 4.4rem); font-weight: 700; line-height: 1.04; letter-spacing: -0.025em; margin: 0; color: var(--cc-ink); }
  .lp-hero p.lead { font-size: var(--fs-lg); line-height: 1.65; color: var(--cc-ink-2); max-width: 30em; margin: 22px 0 0; }
  .lp-ctas { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 32px; }
  .lp-ctas .btn { padding: 13px 24px; font-size: var(--fs-md); text-decoration: none; }
  .lp-note { margin: 12px 4px 0; font-size: var(--fs-xs); color: var(--cc-muted); }
  .lp-board { position: relative; }
  .lp-board td.city { color: var(--cc-letter-dim); }
  .lp-h2 { font-size: clamp(2rem, 3.4vw, 2.6rem); font-weight: 700; line-height: 1.1; letter-spacing: -0.02em; color: var(--cc-ink); }
  .lp-section { padding-top: 72px; padding-bottom: 72px; }
  /* what it does, split by who it is for: the split is the information, so no cards */
  .lp-sides { display: grid; gap: 64px; margin-top: 36px; }
  .lp-side h3 { font-size: var(--fs-xl); font-weight: 700; margin: 0; padding-bottom: 14px; border-bottom: 2px solid var(--cc-ink); color: var(--cc-ink); }
  .lp-side ul { list-style: none; margin: 0; padding: 0; display: grid; column-gap: 40px; }
  .lp-side.seek ul { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .lp-side.hire .lp-side-body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.35fr); gap: 48px; align-items: start; }
  .lp-side.hire .lp-board { margin-top: 18px; }
  .lp-side li { padding: 18px 0 20px; border-bottom: 1px solid var(--cc-line); }
  .lp-side h4 { font-size: var(--fs-md); font-weight: 700; margin: 0 0 6px; color: var(--cc-ink); }
  .lp-side li p { font-size: var(--fs-md); line-height: 1.6; color: var(--cc-ink-2); margin: 0; max-width: 34em; }
  .lp-foot { border-top: 1px solid var(--cc-line); padding-top: 28px; padding-bottom: 28px; display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; font-size: var(--fs-sm); color: var(--cc-muted); }
  .lp-foot strong { color: var(--cc-ink); }
  .lp-foot a { color: inherit; }
  /* The scroll scene. The pin is only as tall as its content and centres itself, so no empty screen sits around it. */
  .lp-scene { --nav: 64px; --pin: 500px; --stage-w: 700px; --stage-h: 500px; --s: 1; --card-top: 40px; --resume-left: 110px; position: relative; margin-top: 40px; height: calc(var(--pin) + 110vh); }
  .lp-pin { position: sticky; top: max(var(--nav), calc((100svh + var(--nav) - var(--pin)) / 2)); height: var(--pin); display: flex; align-items: center; }
  .lp-scene-grid { width: 100%; display: grid; grid-template-columns: minmax(260px, 360px) minmax(0, 1fr); gap: 48px; align-items: center; }
  .lp-steps { list-style: none; margin: 32px 0 0; padding: 0; display: grid; gap: 24px; }
  /* --on is 1 while the step's part of the scene plays. Only the bar marks it: dimmed text would drop below 4.5:1. */
  .lp-steps li { padding-left: 14px; border-left: 3px solid color-mix(in srgb, var(--cc-amber) calc(18% + 82% * var(--on)), transparent); }
  .lp-steps h3 { font-size: var(--fs-lg); font-weight: 700; margin: 0; }
  .lp-steps p { font-size: var(--fs-md); line-height: 1.6; margin: 4px 0 0; color: var(--cc-ink-2); }
  .lp-stage { position: relative; width: var(--stage-w); height: var(--stage-h); perspective: 1400px; perspective-origin: 40% 30%; transform: scale(var(--s)); transform-origin: top center;
    /* the CV is printed paper: light in both themes */
    --paper: #fff; --paper-base: #fbfaf8; --paper-ink: #222; --paper-dim: #5c5c5c; --paper-line: rgba(0, 0, 0, 0.1); }
  /* every level of the resume keeps preserve-3d; no opacity, filter or overflow on these or the depth flattens */
  .lp-resume { position: absolute; left: var(--resume-left); top: 50px; width: 300px; height: 400px; transform-style: preserve-3d; }
  .lp-shadow { position: absolute; inset: 8% 4%; border-radius: 24px; background: rgba(0, 0, 0, 0.32); filter: blur(28px); }
  .lp-sheet { position: absolute; inset: 0; background: var(--paper-base); border: 1px solid var(--paper-line); border-radius: 10px; transform-style: preserve-3d; }
  .lp-beam { position: absolute; left: 0; right: 0; height: 3px; background: var(--cc-board-amber); box-shadow: 0 0 18px 4px rgba(242, 169, 0, 0.5); }
  .lp-layer { position: absolute; left: 20px; right: 20px; padding: 10px 12px; background: var(--paper); border: 1px solid var(--paper-line); border-radius: 6px; font-size: 11px; color: var(--paper-dim); transform-style: preserve-3d; }
  .lp-layer b { display: block; font-weight: 600; color: var(--paper-ink); }
  .lp-layer .head { font-size: 10px; font-weight: 700; letter-spacing: 0.1em; text-transform: uppercase; }
  .lp-layer .line { height: 6px; border-radius: 3px; background: var(--paper-line); margin-top: 6px; }
  .lp-person { display: flex; gap: 10px; align-items: center; }
  .lp-person b { font-size: 13px; font-weight: 700; }
  .lp-person i { width: 36px; height: 36px; border-radius: 50%; background: #d1d3ce; }
  .lp-chips { display: flex; flex-wrap: wrap; column-gap: 6px; margin-top: 8px; transform-style: preserve-3d; }
  /* --hit runs 0 to 1: a matched skill turns from paper into the same green tag it becomes on the score card */
  .lp-chip { display: inline-block; padding: 4px 9px; border-radius: 4px; font-weight: 600; white-space: nowrap; transform-origin: 50% 100%; box-shadow: 0 2px 6px rgba(0, 0, 0, 0.08);
    background: color-mix(in srgb, var(--cc-board) calc(var(--hit) * 100%), var(--paper));
    color: color-mix(in srgb, var(--cc-board-green) calc(var(--hit) * 100%), var(--paper-ink));
    border: 1px solid color-mix(in srgb, var(--cc-board-green) calc(var(--hit) * 60%), var(--paper-line)); }
  .lp-card { position: absolute; right: 0; top: var(--card-top); width: 240px; padding: 18px; background: var(--cc-board); color: var(--cc-letter); border-radius: 5px; box-shadow: 0 0 0 7px var(--cc-steel), 0 24px 60px rgba(0, 0, 0, 0.28); transform-origin: 100% 50%; }
  .lp-card-name { font: 600 var(--fs-xs)/1 var(--cc-cond); letter-spacing: 0.14em; text-transform: uppercase; color: var(--cc-board-amber); }
  .lp-ring { position: relative; width: 110px; height: 110px; margin: 14px auto 12px; }
  .lp-ring svg { transform: rotate(-90deg); fill: none; stroke-width: 8; stroke: var(--cc-cell); }
  .lp-ring svg .got { stroke: var(--cc-board-green); }
  .lp-ring span { position: absolute; inset: 0; display: grid; place-items: center; font: 700 var(--fs-2xl)/1 var(--cc-cond); font-variant-numeric: tabular-nums; }
  .lp-card-tags { display: flex; flex-wrap: wrap; gap: 5px; }
  .lp-card-tags .btag { margin: 0; }
  .lp-card-miss { margin-top: 10px; font-size: var(--fs-xs); color: var(--cc-letter-dim); }
  .lp-card-miss b { font-weight: 600; color: var(--cc-board-red); }
  /* Beside the steps there is less than the stage's full width: shrink it, or the match card runs off the screen. */
  @media (min-width: 961px) and (max-width: 1200px) {
    .lp-scene { --s: 0.85; }
    .lp-stage { transform-origin: 0 50%; margin-right: calc((var(--s) - 1) * var(--stage-w)); }
  }
  @media (min-width: 961px) and (max-width: 1080px) { .lp-scene { --s: 0.72; } }
  @media (max-width: 960px) {
    .lp-wrap { padding-left: 20px; padding-right: 20px; }
    .lp-hero { grid-template-columns: 1fr; gap: 36px; padding-top: 32px; padding-bottom: 56px; }
    .lp-sides { gap: 48px; }
    .lp-side.seek ul { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .lp-side.hire .lp-side-body { grid-template-columns: 1fr; gap: 8px; }
    .lp-scene { --pin: 620px; --s: 0.8; margin-top: 0; }
    .lp-scene-grid { grid-template-columns: minmax(0, 1fr); gap: 16px; }
    .lp-stage { margin: 0 0 calc((var(--s) - 1) * var(--stage-h)) calc(50% - var(--stage-w) / 2); }
  }
  @media (max-width: 760px) { .lp-scene { --nav: 56px; } }
  /* Small screens: the three step names stay in a row and the text below them swaps to the step being shown. */
  @media (max-width: 960px) and (prefers-reduced-motion: no-preference) {
    .lp-steps { position: relative; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-top: 20px; padding-bottom: 62px; }
    .lp-steps li { padding-left: 10px; }
    .lp-steps h3 { font-size: var(--fs-md); }
    .lp-steps p { position: absolute; left: 0; right: 0; bottom: 0; height: 52px; margin: 0; opacity: var(--on); }
  }
  @media (max-width: 640px) {
    .lp-side.seek ul { grid-template-columns: 1fr; }
    .lp-board .city, .lp-board .skills { display: none; }
    .lp-scene { --pin: 555px; --stage-w: 500px; --stage-h: 540px; --s: 0.65; --card-top: 250px; --resume-left: 90px; }
  }
  @media (max-width: 640px) and (max-height: 630px) { .lp-scene { --pin: 490px; --s: 0.52; } }
  /* Nothing to pin: too short a window (a phone on its side), or reduced motion, which shows the finished state. */
  @media (max-height: 520px) { .lp-scene, .lp-pin { height: auto; } .lp-pin { position: static; } }
  @media (prefers-reduced-motion: reduce) { .lp-scene, .lp-pin { height: auto; } .lp-pin { position: static; } }
`;

// The hero board shows example matches for a sample resume.
const HERO_SET =
[ { m: 86, r: "Data Analyst", c: "Bengaluru", s: "None missing", fresh: true },
    { m: 78, r: "Backend Developer", c: "Pune", s: "1 to learn" },
    { m: 71, r: "ML Engineer Intern", c: "Hyderabad", s: "2 to learn" },
    { m: 64, r: "Frontend Developer", c: "Remote", s: "None missing" },
    { m: 47, r: "QA Engineer", c: "Noida", s: "3 to learn" } ];

function HeroBoard() {
  return (
    <div className="lp-board">
      <div className="board-frame" aria-hidden="true">
        <div className="board-scroll">
          <table className="board">
            <caption>Example matches</caption>
            <thead><tr><th>Match</th><th>Role</th><th className="city">City</th><th>Gaps</th></tr></thead>
            <tbody>
              {HERO_SET.map((row, i) => (
                <tr key={i}>
                  <td className={`num ${scoreTone(row.m)}`}><Flap value={row.m} from="" /></td>
                  <td>{row.fresh && <span className="lamp" />}<Flap value={row.r} from="" /></td>
                  <td className="city"><Flap value={row.c} from="" /></td>
                  <td className="dim"><Flap value={row.s} from="" /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <p className="lp-note">An example board. Yours is ranked against your own resume, with the missing skills one tap away.</p>
    </div>
  );
}

const ease = [0.16, 1, 0.3, 1];

// What a recruiter sees for one posting: the same board, columns and status words as the recruiter dashboard.
const APPLICANTS = [
  { m: 92, n: "Priya Sharma", k: "5 of 5", s: "Shortlisted", tone: "amber" },
  { m: 84, n: "Arjun Kumar", k: "4 of 5", s: "Pending", tone: "dim" },
  { m: 77, n: "Meera Iyer", k: "4 of 5", s: "Accepted", tone: "green" },
  { m: 58, n: "Rahul Verma", k: "2 of 5", s: "Rejected", tone: "red" },
];

function ApplicantsBoard() {
  return (
    <div className="lp-board">
      <div className="board-frame" aria-hidden="true">
        <div className="board-scroll">
          <table className="board">
            <caption>Applicants for Python Developer</caption>
            <thead><tr><th>Match</th><th>Candidate</th><th className="skills">Skills</th><th>Status</th></tr></thead>
            <tbody>
              {APPLICANTS.map((a) => (
                <tr key={a.n}>
                  <td className={`num ${scoreTone(a.m)}`}>{a.m}</td>
                  <td>{a.n}</td>
                  <td className="skills dim">{a.k}</td>
                  <td className={a.tone}><Flap value={a.s} cells /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <p className="lp-note">An example posting. Each row opens to the skills that candidate has and lacks.</p>
    </div>
  );
}

// What the product does, split by the two people it serves. Every line describes a shipped feature.
const SIDES = [
  { h: "If you're looking for a job", cls: "seek", items: [
    { t: "Skills read from your resume", d: "Ordinary PDFs and scanned pages both work." },
    { t: "Matches you can check", d: "Every score lists the required skills you have and the ones you're missing." },
    { t: "Resume feedback", d: "Section scores, rewritten bullet points and tips for resume scanners, for the job you pick." },
    { t: "A plan for the gaps", d: "Missing skills become a learning plan, and skills you learn raise your scores." },
    { t: "Live openings", d: "Current jobs from Himalayas and Jobicy, ranked against your resume." },
    { t: "An application tracker", d: "Every application in one place, with tailored bullets and a practice interview for each." },
  ] },
  { h: "If you're hiring", cls: "hire", items: [
    { t: "Ranked applicants", d: "Applicants are ranked by required-skill coverage plus how closely each resume reads like the job." },
    { t: "Bulk upload", d: "Add PDFs you already have, up to 200 per job; they're ranked with everyone who applied." },
    { t: "Clear decisions", d: "Shortlist, accept or reject, and the candidate sees the status on their dashboard." },
  ] },
];

/* ── Scroll-driven 3D scene: a resume tilts, gets scanned, explodes into layers, skills lift out and match ── */
const RESUME_SKILLS = [
  { l:"Python", hit:true }, { l:"Machine Learning", hit:true }, { l:"SQL", hit:true },
  { l:"Docker", hit:true }, { l:"PyTorch", hit:false }, { l:"Pandas", hit:false },
];
const STEPS = [
  { t:"Reads your PDF", d:"The first 5 pages, or the first 2 when they are scanned." },
  { t:"Pulls out the skills", d:"Each skill gets one name, so synonyms count." },
  { t:"Scores the match", d:"Required skills you have, plus how closely your resume reads like the job." },
];
const RING_C = 2 * Math.PI * 42;

function Layer({ explode, z, top, height, children }) {
  const transform = useTransform(explode, v => `translateZ(${v * z}px)`);
  const boxShadow = useTransform(explode, v => `0 ${2 + v*z*0.3}px ${4 + v*z*0.6}px rgba(0,0,0,${0.04 + v*0.08})`);
  return <motion.div className="lp-layer" style={{ top, height, transform, boxShadow }}>{children}</motion.div>;
}

function Chip({ p, rotX, i, label, hit }) {
  const a = 0.45 + i*0.025;
  const lift = useTransform(p, [a, a + 0.15], [0, 1]);
  // stand up: undo the forward tilt; the row container undoes the spin, so chips end upright and facing the viewer
  const z = useTransform(lift, v => v*90);
  const unX = useTransform([lift, rotX], ([t, r]) => -r*t);
  const transform = useMotionTemplate`translateZ(${z}px) rotateX(${unX}deg)`;
  const m = 0.68 + i*0.02;
  const matched = useTransform(p, [m, m + 0.06], [0, hit ? 1 : 0]);
  return <motion.span className="lp-chip" style={{ transform, "--hit": matched }}>{label}</motion.span>;
}

function StepCaption({ p, i, step }) {
  // the first step is on from the start and the last stays on; between steps one is fully off before the next comes on
  const from = i === 0 ? -1 : i / 3, to = i === STEPS.length - 1 ? 2 : (i + 1) / 3;
  const on = useTransform(p, [from, from + 0.03, to - 0.03, to], [0, 1, 1, 0]);
  return <motion.li style={{ "--on": on }}><h3>{step.t}</h3><p>{step.d}</p></motion.li>;
}

function Section2() {
  const ref = useRef(null);
  const reduce = useReducedMotion();
  const { scrollYProgress } = useScroll({ target:ref, offset:["start 20%", "end 90%"] }); // about where .lp-pin sticks and lets go
  const smooth = useSpring(scrollYProgress, { stiffness:140, damping:30, mass:0.4 });
  const still = useMotionValue(0.95);
  const p = reduce ? still : smooth; // reduced motion: show the finished state, no scrubbing

  const rotX = useTransform(p, [0, 0.3], [8, 56]);
  const rotZ = useTransform(p, [0, 0.3], [-4, -36]);
  const groupTransform = useMotionTemplate`rotateX(${rotX}deg) rotateZ(${rotZ}deg)`;
  const scanTop = useTransform(p, [0.04, 0.3], ["0%", "100%"]);
  const scanOpacity = useTransform(p, [0.03, 0.06, 0.27, 0.31], [0, 1, 1, 0]);
  const explode = useTransform(p, [0.28, 0.55], [0, 1]);
  const level = useTransform(p, [0.45, 0.65], [0, 1]);
  const chipRowGap = useTransform(level, [0, 1], ["4px", "40px"]); // tight while flat so the 2 rows fit the card, room to stand once lifted
  const chipRowTransform = useMotionTemplate`rotateZ(${useTransform([level, rotZ], ([t, r]) => -r*t)}deg)`; // rows turn level with the screen
  const floorScale = useTransform(explode, [0, 1], [1, 1.15]);

  const cardRotY = useTransform(p, [0.6, 0.8], [-50, -12]);
  const cardX = useTransform(p, [0.6, 0.8], [80, 0]);
  const cardOpacity = useTransform(p, [0.6, 0.72], [0, 1]);
  const cardTransform = useMotionTemplate`translateX(${cardX}px) rotateY(${cardRotY}deg)`;
  const ringOffset = useTransform(p, [0.7, 0.9], [RING_C, RING_C * (1 - 0.87)]);
  const score = useTransform(p, [0.7, 0.9], [0, 87], { clamp:true });
  const scoreText = useTransform(score, v => `${Math.round(v)}%`);

  return (
    <section ref={ref} className="lp-scene" aria-labelledby="lp-scene-h">
      <div className="lp-pin">
        <div className="lp-wrap lp-scene-grid">

          <div>
            <h2 id="lp-scene-h" className="lp-h2">From resume to ranked match.</h2>
            <ol className="lp-steps">
              {STEPS.map((s, i) => <StepCaption key={i} p={p} i={i} step={s}/>)}
            </ol>
          </div>

          <div className="lp-stage" aria-hidden="true">
            <motion.div className="lp-resume" style={{ transform:groupTransform }}>
              <motion.div className="lp-shadow" style={{ transform:"translateZ(-60px)", scale:floorScale }}/>
              <div className="lp-sheet">
                {/* a leaf, so its opacity can't flatten anything */}
                <motion.div className="lp-beam" style={{ top:scanTop, opacity:scanOpacity, transform:"translateZ(2px)" }}/>
              </div>

              <Layer explode={explode} z={130} top={20} height={64}>
                <div className="lp-person"><i/><div><b>Sarah Martinez</b>Final-year CS student</div></div>
              </Layer>

              <Layer explode={explode} z={95} top={96} height={80}>
                <div className="head">Experience</div>
                <b>ML intern, TechCorp, 2025</b>
                {["100%", "86%"].map((width) => <div key={width} className="line" style={{ width }}/>)}
              </Layer>

              <Layer explode={explode} z={60} top={188} height={112}>
                <div className="head">Skills</div>
                <motion.div className="lp-chips" style={{ rowGap:chipRowGap, transform:chipRowTransform }}>
                  {RESUME_SKILLS.map((s, i) => <Chip key={s.l} p={p} rotX={rotX} i={i} label={s.l} hit={s.hit}/>)}
                </motion.div>
              </Layer>

              <Layer explode={explode} z={25} top={312} height={60}>
                <div className="head">Education</div>
                <b>B.Tech Computer Science</b>
              </Layer>
            </motion.div>

            {/* match card swings in once the skills are lifted */}
            <motion.div className="lp-card" style={{ transform:cardTransform, opacity:cardOpacity }}>
              <div className="lp-card-name">ML Engineer match</div>
              <div className="lp-ring">
                <svg width="110" height="110" viewBox="0 0 100 100">
                  <circle cx="50" cy="50" r="42"/>
                  <motion.circle className="got" cx="50" cy="50" r="42" strokeDasharray={RING_C} style={{ strokeDashoffset:ringOffset }}/>
                </svg>
                <motion.span>{scoreText}</motion.span>
              </div>
              <div className="lp-card-tags">
                {RESUME_SKILLS.filter(s => s.hit).map(s => <span key={s.l} className="btag have">{s.l}</span>)}
              </div>
              <div className="lp-card-miss">Missing: <b>Kubernetes</b></div>
            </motion.div>
          </div>

        </div>
      </div>
    </section>
  );
}

export default function LandingPage() {
  return (
    <div className="lp">
      <style>{css}</style>

      <section className="lp-wrap lp-hero">
        <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, ease }}>
          <h1>Hiring, with less guesswork.</h1>
          <p className="lead">Upload your resume and see which jobs fit, which skills you are missing, and what to learn next. Recruiters get applicants ranked against each job, with the reasons shown.</p>
          <div className="lp-ctas">
            <Link to="/register" className="btn btn-primary">Create account</Link>
            <Link to="/login" className="btn btn-secondary">Sign in</Link>
          </div>
        </motion.div>
        <motion.div initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, delay: 0.1, ease }}>
          <HeroBoard />
        </motion.div>
      </section>

      <Section2 />

      <section className="lp-wrap lp-section" aria-labelledby="lp-does-h">
        <h2 id="lp-does-h" className="lp-h2" style={{ margin: 0 }}>What IntelliHire does</h2>
        <div className="lp-sides">
          {SIDES.map((side) => (
            <div key={side.h} className={`lp-side ${side.cls}`}>
              <h3>{side.h}</h3>
              <div className="lp-side-body">
                <ul>
                  {side.items.map((f) => <li key={f.t}><h4>{f.t}</h4><p>{f.d}</p></li>)}
                </ul>
                {side.cls === "hire" && <ApplicantsBoard />}
              </div>
            </div>
          ))}
        </div>
      </section>


      <footer className="lp-wrap">
        <div className="lp-foot">
          <span><strong>IntelliHire</strong> ranks jobs against your resume and shows what is missing.</span>
          <span><Link to="/terms">Terms</Link> · <Link to="/privacy">Privacy</Link> · <Link to="/grievance">Grievance</Link> · © 2026 IntelliHire</span>
        </div>
      </footer>
    </div>
  );
}
