import React, { useEffect, useRef, useState } from "react";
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
  .lp-hero p.lead { font-size: 17.5px; line-height: 1.65; color: var(--cc-ink-2); max-width: 30em; margin: 22px 0 0; }
  .lp-ctas { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 32px; }
  .lp-ctas .btn { padding: 13px 24px; font-size: 15.5px; text-decoration: none; }
  .lp-note { margin: 12px 4px 0; font-size: 13.5px; color: var(--cc-muted); }
  .lp-board { position: relative; }
  .lp-board td.city { color: var(--cc-letter-dim); }
  .lp-h2 { font-size: clamp(2rem, 3.4vw, 2.6rem); font-weight: 700; line-height: 1.1; letter-spacing: -0.02em; color: var(--cc-ink); }
  .lp-section { padding-top: 72px; padding-bottom: 72px; }
  /* what it does, split by who it is for: the split is the information, so no cards */
  .lp-sides { display: grid; gap: 64px; margin-top: 36px; }
  .lp-side h3 { font-size: 20px; font-weight: 700; margin: 0; padding-bottom: 14px; border-bottom: 2px solid var(--cc-ink); color: var(--cc-ink); }
  .lp-side ul { list-style: none; margin: 0; padding: 0; display: grid; column-gap: 40px; }
  .lp-side.seek ul { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .lp-side.hire .lp-side-body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.35fr); gap: 48px; align-items: start; }
  .lp-side.hire .lp-board { margin-top: 18px; }
  .lp-side li { padding: 18px 0 20px; border-bottom: 1px solid var(--cc-line); }
  .lp-side h4 { font-size: 16.5px; font-weight: 700; margin: 0 0 6px; color: var(--cc-ink); }
  .lp-side li p { font-size: 15px; line-height: 1.6; color: var(--cc-ink-2); margin: 0; max-width: 34em; }
  .lp-cta { background: var(--cc-board); border-radius: 10px; padding: 48px 40px; box-shadow: 0 0 0 8px var(--cc-steel); margin: 8px; }
  .lp-cta h2 { font: 700 clamp(2rem, 4vw, 3rem)/1.05 var(--cc-cond); text-transform: uppercase; letter-spacing: 0.02em; color: var(--cc-letter); margin: 0 0 12px; }
  .lp-cta p { font-size: 16px; color: var(--cc-letter-dim); max-width: 34em; margin: 0 0 26px; }
  .lp-cta a { display: inline-flex; align-items: center; gap: 8px; background: var(--cc-letter); color: #121212; border-radius: 6px; padding: 12px 22px; font-weight: 600; text-decoration: none; transition: background-color 0.15s ease; }
  .lp-cta a:hover { background: #fff; }
  .lp-foot { border-top: 1px solid var(--cc-line); padding-top: 28px; padding-bottom: 28px; display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; font-size: 14px; color: var(--cc-muted); }
  .lp-foot strong { color: var(--cc-ink); }
  .lp-foot a { color: inherit; }
  @media (max-width: 960px) {
    .lp-wrap { padding-left: 20px; padding-right: 20px; }
    .lp-hero { grid-template-columns: 1fr; gap: 36px; padding-top: 32px; padding-bottom: 56px; }
    .lp-sides { gap: 48px; }
    .lp-side.seek ul { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .lp-side.hire .lp-side-body { grid-template-columns: 1fr; gap: 8px; }
    .lp-scene-grid { grid-template-columns: 1fr !important; gap: 8px !important; padding: 0 20px !important; }
    .lp-steps { flex-direction: row !important; gap: 12px !important; }
    .lp-steps p { display: none; }
    .lp-steps h3 { font-size: 15px !important; }
    .lp-stage { transform: scale(0.8); transform-origin: top center; margin: 0 0 -112px calc(50% - 350px); }
  }
  @media (max-width: 640px) {
    .lp-side.seek ul { grid-template-columns: 1fr; }
    .lp-board .city, .lp-board .skills { display: none; }
    .lp-cta { padding: 32px 22px; }
    .lp-stage { transform: scale(0.5); margin-bottom: -280px; }
  }
`;

// The hero board cycles through example matches for a sample resume.
const HERO_SETS = [
  [ { m: 86, r: "Data Analyst", c: "Bengaluru", s: "None missing", fresh: true },
    { m: 78, r: "Backend Developer", c: "Pune", s: "1 to learn" },
    { m: 71, r: "ML Engineer Intern", c: "Hyderabad", s: "2 to learn" },
    { m: 64, r: "Frontend Developer", c: "Remote", s: "None missing" },
    { m: 47, r: "QA Engineer", c: "Noida", s: "3 to learn" } ],
  [ { m: 91, r: "Python Developer", c: "Remote", s: "None missing", fresh: true },
    { m: 82, r: "Data Engineer", c: "Chennai", s: "1 to learn" },
    { m: 69, r: "Cloud Associate", c: "Gurugram", s: "2 to learn" },
    { m: 58, r: "Product Analyst", c: "Mumbai", s: "1 to learn" },
    { m: 44, r: "DevOps Trainee", c: "Pune", s: "3 to learn" } ],
];

function HeroBoard() {
  const reduce = useReducedMotion();
  const [set, setSet] = useState(0);
  useEffect(() => {
    if (reduce) return undefined;
    const id = setInterval(() => setSet((n) => (n + 1) % HERO_SETS.length), 5200);
    return () => clearInterval(id);
  }, [reduce]);
  return (
    <div className="lp-board">
      <div className="board-frame" aria-hidden="true">
        <div className="board-scroll">
          <table className="board">
            <caption>Example matches</caption>
            <thead><tr><th>Match</th><th>Role</th><th className="city">City</th><th>Gaps</th></tr></thead>
            <tbody>
              {HERO_SETS[set].map((row, i) => (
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
    { t: "Skills read from your resume", d: "Text and scanned PDFs both work; scanned pages go through OCR." },
    { t: "Matches you can check", d: "Every score lists the required skills you have and the ones you're missing." },
    { t: "Resume feedback", d: "Section scores, rewritten bullet points and ATS tips for the job you pick." },
    { t: "A plan for the gaps", d: "Missing skills become a learning plan, and skills you learn raise your scores." },
    { t: "Live openings", d: "Current jobs from Himalayas, Jobicy and Adzuna, ranked against your resume." },
    { t: "An application tracker", d: "Every application in one place, with tailored bullets and a practice interview for each." },
  ] },
  { h: "If you're hiring", cls: "hire", items: [
    { t: "Ranked applicants", d: "Applicants are ranked by required-skill coverage plus how closely each resume reads like the job." },
    { t: "Bulk upload", d: "Add up to 20 PDFs at a time; they're ranked with everyone who applied." },
    { t: "Clear decisions", d: "Shortlist, accept or reject, and the candidate sees the status on their dashboard." },
  ] },
];

/* ── Scroll-driven 3D scene: a resume tilts, gets scanned, explodes into layers, skills lift out and match ── */
const RESUME_SKILLS = [
  { l:"Python", hit:true }, { l:"Machine Learning", hit:true }, { l:"SQL", hit:true },
  { l:"Docker", hit:true }, { l:"PyTorch", hit:false }, { l:"Pandas", hit:false },
];
const STEPS = [
  { t:"Reads every line", d:"Text PDFs are parsed directly; scanned ones go through OCR." },
  { t:"Pulls out the skills", d:"Each skill gets one name, so synonyms count." },
  { t:"Scores the match", d:"Required skills you have, plus how closely your resume reads like the job." },
];
const RING_C = 2 * Math.PI * 42;

const paperBlock = { position:"absolute", left:20, right:20, background:"#fff", color:"#121212", borderRadius:8, border:"1px solid rgba(0,0,0,0.07)", padding:"10px 12px", transformStyle:"preserve-3d" };
const line = (w, o=0.08) => <div style={{ width:w, height:6, borderRadius:3, background:`rgba(0,0,0,${o})`, marginTop:6 }}/>;

function Layer({ explode, z, top, height, children }) {
  const transform = useTransform(explode, v => `translateZ(${v * z}px)`);
  const boxShadow = useTransform(explode, v => `0 ${2 + v*z*0.3}px ${4 + v*z*0.6}px rgba(0,0,0,${0.04 + v*0.08})`);
  return <motion.div style={{ ...paperBlock, top, height, transform, boxShadow }}>{children}</motion.div>;
}

function Chip({ p, rotX, i, label, hit }) {
  const a = 0.45 + i*0.025;
  const lift = useTransform(p, [a, a + 0.15], [0, 1]);
  // stand up: undo the forward tilt; the row container undoes the spin, so chips end upright and facing the viewer
  const z = useTransform(lift, v => v*90);
  const unX = useTransform([lift, rotX], ([t, r]) => -r*t);
  const transform = useMotionTemplate`translateZ(${z}px) rotateX(${unX}deg)`;
  const m = 0.68 + i*0.02;
  const background = useTransform(p, [m, m + 0.06], ["#ffffff", hit ? "#121212" : "#ffffff"]);
  const color = useTransform(p, [m, m + 0.06], ["#333333", hit ? "#ffffff" : "#6b6b6b"]);
  return (
    <motion.span style={{ display:"inline-block", padding:"4px 9px", borderRadius:9999, fontSize:11, fontWeight:600, border:"1px solid rgba(0,0,0,0.12)", whiteSpace:"nowrap", transformOrigin:"50% 100%", transform, background, color, boxShadow:"0 2px 6px rgba(0,0,0,0.08)" }}>
      {label}
    </motion.span>
  );
}

function StepCaption({ p, i, step }) {
  const a = i / 3, b = (i + 1) / 3;
  // only the bar marks the active step: dimming the text would drop it below 4.5:1
  const bar = useTransform(p, [a - 0.04, a, b, b + 0.04], [0.18, 1, 1, 0.18]);
  return (
    <li style={{ display:"flex", gap:14 }}>
      <motion.span style={{ width:3, flexShrink:0, borderRadius:2, background:"var(--cc-amber)", opacity:bar }}/>
      <div>
        <h3 style={{ fontSize:18, fontWeight:700, margin:0, color:"var(--cc-ink)" }}>{step.t}</h3>
        <p style={{ fontSize:15, lineHeight:1.6, margin:"4px 0 0", color:"var(--cc-ink-2)" }}>{step.d}</p>
      </div>
    </li>
  );
}

function Section2() {
  const ref = useRef(null);
  const reduce = useReducedMotion();
  const { scrollYProgress } = useScroll({ target:ref, offset:["start start", "end end"] });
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
    <section ref={ref} className="lp-scene" aria-labelledby="lp-scene-h" style={{ position:"relative", height: reduce ? "auto" : "240vh" }}>
      <div style={{ position: reduce ? "relative" : "sticky", top:64, height: reduce ? "auto" : "calc(100vh - 64px)", padding: reduce ? "48px 0" : 0, display:"flex", alignItems:"center" }}>
        <div className="lp-scene-grid" style={{ maxWidth:1200, width:"100%", margin:"0 auto", padding:"0 40px", display:"grid", gridTemplateColumns:"minmax(260px, 360px) 1fr", gap:48, alignItems:"center" }}>

          <div className="lp-scene-copy">
            <h2 id="lp-scene-h" className="lp-h2" style={{ margin:"0 0 32px" }}>From resume to ranked match.</h2>
            <ol className="lp-steps" style={{ listStyle:"none", padding:0, margin:0, display:"flex", flexDirection:"column", gap:24 }}>
              {STEPS.map((s, i) => <StepCaption key={i} p={p} i={i} step={s}/>)}
            </ol>
          </div>

          <div className="lp-stage" aria-hidden="true" style={{ position:"relative", width:700, height:560, perspective:1400, perspectiveOrigin:"40% 30%" }}>
            {/* 3D resume group — every level keeps preserve-3d; no opacity/filter/overflow here or the depth flattens */}
            <motion.div style={{ position:"absolute", left:110, top:70, width:300, height:400, transformStyle:"preserve-3d", transform:groupTransform }}>
              {/* floor shadow */}
              <motion.div style={{ position:"absolute", inset:"8% 4%", borderRadius:24, background:"rgba(0,0,0,0.32)", filter:"blur(28px)", transform:"translateZ(-60px)", scale:floorScale }}/>
              {/* paper base */}
              <div style={{ position:"absolute", inset:0, background:"#fbfaf8", borderRadius:12, border:"1px solid rgba(0,0,0,0.08)", boxShadow:"0 1px 2px rgba(0,0,0,0.06)", transformStyle:"preserve-3d" }}>
                {/* scan beam — a leaf, so its opacity can't flatten anything */}
                <motion.div style={{ position:"absolute", left:0, right:0, top:scanTop, height:3, background:"#F2A900", boxShadow:"0 0 18px 4px rgba(242,169,0,0.5)", opacity:scanOpacity, transform:"translateZ(2px)" }}/>
              </div>

              <Layer explode={explode} z={130} top={20} height={64}>
                <div style={{ display:"flex", gap:10, alignItems:"center" }}>
                  <div style={{ width:36, height:36, borderRadius:"50%", background:"linear-gradient(135deg,#BFC2BD,#E3E4E0)" }}/>
                  <div>
                    <div style={{ fontSize:13, fontWeight:700, color:"#222" }}>Sarah Martinez</div>
                    <div style={{ fontSize:11, color:"#5c5c5c" }}>Final-year CS student</div>
                  </div>
                </div>
              </Layer>

              <Layer explode={explode} z={95} top={96} height={80}>
                <div style={{ fontSize:10, fontWeight:700, color:"#5c5c5c", textTransform:"uppercase", letterSpacing:"0.1em" }}>Experience</div>
                <div style={{ fontSize:11, fontWeight:600, color:"#333", marginTop:4 }}>ML intern, TechCorp, 2025</div>
                {line("100%")}{line("86%")}{line("64%")}
              </Layer>

              <Layer explode={explode} z={60} top={188} height={112}>
                <div style={{ fontSize:10, fontWeight:700, color:"#5c5c5c", textTransform:"uppercase", letterSpacing:"0.1em", marginBottom:8 }}>Skills</div>
                <motion.div style={{ display:"flex", flexWrap:"wrap", columnGap:6, rowGap:chipRowGap, transformStyle:"preserve-3d", transform:chipRowTransform }}>
                  {RESUME_SKILLS.map((s, i) => <Chip key={s.l} p={p} rotX={rotX} i={i} label={s.l} hit={s.hit}/>)}
                </motion.div>
              </Layer>

              <Layer explode={explode} z={25} top={312} height={60}>
                <div style={{ fontSize:10, fontWeight:700, color:"#5c5c5c", textTransform:"uppercase", letterSpacing:"0.1em" }}>Education</div>
                <div style={{ fontSize:11, fontWeight:600, color:"#333", marginTop:4 }}>B.Tech Computer Science</div>
              </Layer>
            </motion.div>

            {/* match card swings in once the skills are lifted */}
            <motion.div style={{ position:"absolute", right:0, top:60, width:240, background:"#121212", color:"#F4F4F0", borderRadius:6, padding:18, boxShadow:"0 0 0 7px #8E9399, 0 24px 60px rgba(0,0,0,0.28)", transformOrigin:"100% 50%", transform:cardTransform, opacity:cardOpacity }}>
              <div style={{ font:"600 13px/1 'Barlow Condensed',sans-serif", letterSpacing:"0.14em", textTransform:"uppercase", color:"#F2A900" }}>ML Engineer match</div>
              <div style={{ position:"relative", width:110, height:110, margin:"14px auto 12px" }}>
                <svg width="110" height="110" viewBox="0 0 100 100" style={{ transform:"rotate(-90deg)" }}>
                  <circle cx="50" cy="50" r="42" fill="none" stroke="#2A2A2A" strokeWidth="8"/>
                  <motion.circle cx="50" cy="50" r="42" fill="none" stroke="#8FDA99" strokeWidth="8" strokeLinecap="butt" strokeDasharray={RING_C} style={{ strokeDashoffset:ringOffset }}/>
                </svg>
                <motion.span style={{ position:"absolute", inset:0, display:"flex", alignItems:"center", justifyContent:"center", font:"700 30px/1 'Barlow Condensed',sans-serif", color:"#F4F4F0", fontVariantNumeric:"tabular-nums" }}>{scoreText}</motion.span>
              </div>
              <div style={{ display:"flex", flexWrap:"wrap", gap:5 }}>
                {RESUME_SKILLS.filter(s => s.hit).map(s => <span key={s.l} className="btag have" style={{ margin:0, fontSize:11.5 }}>{s.l}</span>)}
              </div>
              <div style={{ fontSize:12.5, color:"#A9ABA6", marginTop:10 }}>Missing: <span style={{ color:"#FF7A6E", fontWeight:600 }}>Kubernetes</span></div>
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
          <h1>Hiring, without the guesswork.</h1>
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

      <section className="lp-wrap" style={{ paddingBottom: 72 }}>
        <div className="lp-cta">
          <h2>See where your resume stands</h2>
          <p>Upload a PDF and get jobs ranked against it, with the missing skills named.</p>
          <Link to="/register">Create account</Link>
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
