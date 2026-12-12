import React, { useRef } from "react";
import { Link } from "react-router-dom";
import { motion, useInView, useScroll, useTransform, useSpring, useMotionTemplate, useMotionValue, useReducedMotion } from "framer-motion";

const responsiveCss = `
  @media (max-width: 960px) {
    .lp-hero { flex-direction: column !important; padding: 32px 20px 0 !important; min-height: 0 !important; gap: 24px !important; }
    .lp-hero-copy { width: 100% !important; padding-top: 24px !important; }
    .lp-hero-art { flex: none !important; width: 100%; max-width: 560px; align-self: center; }
    .lp-section { padding-left: 20px !important; padding-right: 20px !important; }
    .lp-grid { grid-template-columns: repeat(2, 1fr) !important; }
    .lp-scene-grid { grid-template-columns: 1fr !important; gap: 8px !important; padding: 0 20px !important; }
    .lp-scene-copy h2 { font-size: 30px !important; margin-bottom: 16px !important; }
    .lp-steps { flex-direction: row !important; gap: 12px !important; }
    .lp-steps p { display: none; }
    .lp-steps h3 { font-size: 14px !important; }
    .lp-stage { transform: scale(0.8); transform-origin: top center; margin: 0 0 -112px calc(50% - 350px); }
  }
  @media (max-width: 640px) {
    .lp-hero-art { height: 440px !important; }
    .lp-hero-art .lp-card-parse { display: none; }
    .lp-hero-art .lp-card-match { left: 50% !important; margin-left: -130px; }
    .lp-grid { grid-template-columns: 1fr !important; }
    .lp-cta { padding: 40px 24px !important; }
    .lp-stage { transform: scale(0.5); margin-bottom: -280px; }
  }
`;

const stagger = (sc=0.1,dc=0) => ({ hidden:{}, show:{ transition:{ staggerChildren:sc, delayChildren:dc }}});
const fadeUp = { hidden:{ opacity:0, y:24 }, show:{ opacity:1, y:0, transition:{ duration:0.6, ease:[0.16,1,0.3,1] }}};
const scalePop = { hidden:{ scale:0.85 }, show:{ scale:1, transition:{ duration:0.5, ease:[0.16,1,0.3,1] }}};

const glass = { background:"rgba(255,255,255,0.85)", backdropFilter:"blur(20px)", WebkitBackdropFilter:"blur(20px)", border:"1px solid rgba(255,255,255,0.9)", boxShadow:"0 20px 60px rgba(0,0,0,0.12), 0 4px 16px rgba(0,0,0,0.06)", borderRadius:20 };

const P = ({children,bg="#fff",c="#555",b="1px solid #e0e0e0",fw=500,fs=12}) => (
  <span style={{display:"inline-flex",alignItems:"center",padding:"4px 12px",borderRadius:9999,fontSize:fs,fontWeight:fw,whiteSpace:"nowrap",background:bg,color:c,border:b,lineHeight:1.3}}>{children}</span>
);

const Donut = () => {
  const r=40, cx=50, cy=50, C=2*Math.PI*r;
  return (
    <svg width="100" height="100" viewBox="0 0 100 100" style={{display:"block",margin:"4px auto 8px"}}>
      <circle cx={cx} cy={cy} r={r} fill="none" stroke="#e5e5e5" strokeWidth="8"/>
      <motion.circle cx={cx} cy={cy} r={r} fill="none" stroke="#E8521A" strokeWidth="8" strokeLinecap="round"
        strokeDasharray={C} initial={{strokeDashoffset:C}} animate={{strokeDashoffset:C-(0.87*C)}}
        transition={{duration:1.4,ease:[0.16,1,0.3,1],delay:0.5}}
        style={{transform:"rotate(-90deg)",transformOrigin:"center"}}/>
      <text x={cx} y={cy-3} textAnchor="middle" fontSize="22" fontWeight="800" fill="#1a1a1a">87%</text>
      <text x={cx} y={cy+11} textAnchor="middle" fontSize="11" fill="rgba(0,0,0,0.58)">match</text>
    </svg>
  );
};

/* ── Scroll-driven 3D scene: a resume tilts, gets scanned, explodes into layers, skills lift out and match ── */
const RESUME_SKILLS = [
  { l:"Python", hit:true }, { l:"Machine Learning", hit:true }, { l:"SQL", hit:true },
  { l:"Docker", hit:true }, { l:"PyTorch", hit:false }, { l:"Pandas", hit:false },
];
const STEPS = [
  { t:"Reads every line", d:"Text PDFs are parsed directly; scanned ones go through OCR." },
  { t:"Pulls out the skills", d:"Each skill is mapped to a shared ontology, so synonyms count." },
  { t:"Scores the match", d:"Semantic similarity plus required-skill coverage, explained." },
];
const RING_C = 2 * Math.PI * 42;

const paperBlock = { position:"absolute", left:20, right:20, background:"#fff", borderRadius:8, border:"1px solid rgba(0,0,0,0.07)", padding:"10px 12px", transformStyle:"preserve-3d" };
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
  const background = useTransform(p, [m, m + 0.06], ["#ffffff", hit ? "#B83E17" : "#ffffff"]);
  const color = useTransform(p, [m, m + 0.06], ["#333333", hit ? "#ffffff" : "#6b6b6b"]);
  return (
    <motion.span style={{ display:"inline-block", padding:"4px 9px", borderRadius:9999, fontSize:11, fontWeight:600, border:"1px solid rgba(0,0,0,0.12)", whiteSpace:"nowrap", transformOrigin:"50% 100%", transform, background, color, boxShadow:"0 2px 6px rgba(0,0,0,0.08)" }}>
      {label}
    </motion.span>
  );
}

function StepCaption({ p, i, step }) {
  const a = i / 3, b = (i + 1) / 3;
  const color = useTransform(p, [a - 0.04, a, b, b + 0.04], ["#6b6b6b", "#111111", "#111111", "#6b6b6b"]);
  const bar = useTransform(p, [a - 0.04, a, b, b + 0.04], ["#e2e2e2", "#B83E17", "#B83E17", "#e2e2e2"]);
  return (
    <li style={{ display:"flex", gap:14 }}>
      <motion.span style={{ width:3, flexShrink:0, borderRadius:2, background:bar }}/>
      <div>
        <motion.h3 style={{ fontSize:18, fontWeight:700, margin:0, color }}>{step.t}</motion.h3>
        <motion.p style={{ fontSize:14, lineHeight:1.6, margin:"4px 0 0", color }}>{step.d}</motion.p>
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
    <section ref={ref} className="lp-scene" style={{ position:"relative", height:"300vh" }}>
      <div style={{ position:"sticky", top:72, height:"calc(100vh - 72px)", display:"flex", alignItems:"center" }}>
        <div className="lp-scene-grid" style={{ maxWidth:1200, width:"100%", margin:"0 auto", padding:"0 40px", display:"grid", gridTemplateColumns:"minmax(260px, 360px) 1fr", gap:48, alignItems:"center" }}>

          <div className="lp-scene-copy">
            <h2 style={{ fontSize:40, fontWeight:800, color:"#111", lineHeight:1.1, letterSpacing:"-0.03em", margin:"0 0 32px" }}>From resume to ranked match.</h2>
            <ol className="lp-steps" style={{ listStyle:"none", padding:0, margin:0, display:"flex", flexDirection:"column", gap:24 }}>
              {STEPS.map((s, i) => <StepCaption key={i} p={p} i={i} step={s}/>)}
            </ol>
          </div>

          <div className="lp-stage" aria-hidden="true" style={{ position:"relative", width:700, height:560, perspective:1400, perspectiveOrigin:"40% 30%" }}>
            {/* 3D resume group — every level keeps preserve-3d; no opacity/filter/overflow here or the depth flattens */}
            <motion.div style={{ position:"absolute", left:110, top:70, width:300, height:400, transformStyle:"preserve-3d", transform:groupTransform }}>
              {/* floor shadow */}
              <motion.div style={{ position:"absolute", inset:"8% 4%", borderRadius:24, background:"rgba(60,40,90,0.35)", filter:"blur(28px)", transform:"translateZ(-60px)", scale:floorScale }}/>
              {/* paper base */}
              <div style={{ position:"absolute", inset:0, background:"#fbfaf8", borderRadius:12, border:"1px solid rgba(0,0,0,0.08)", boxShadow:"0 1px 2px rgba(0,0,0,0.06)", transformStyle:"preserve-3d" }}>
                {/* scan beam — a leaf, so its opacity can't flatten anything */}
                <motion.div style={{ position:"absolute", left:0, right:0, top:scanTop, height:3, background:"#E8521A", boxShadow:"0 0 18px 4px rgba(232,82,26,0.45)", opacity:scanOpacity, transform:"translateZ(2px)" }}/>
              </div>

              <Layer explode={explode} z={130} top={20} height={64}>
                <div style={{ display:"flex", gap:10, alignItems:"center" }}>
                  <div style={{ width:36, height:36, borderRadius:"50%", background:"linear-gradient(135deg,#d6d0e6,#ece8f4)" }}/>
                  <div>
                    <div style={{ fontSize:13, fontWeight:700, color:"#222" }}>Sarah Martinez</div>
                    <div style={{ fontSize:11, color:"#5c5c5c" }}>Senior ML Engineer</div>
                  </div>
                </div>
              </Layer>

              <Layer explode={explode} z={95} top={96} height={80}>
                <div style={{ fontSize:10, fontWeight:700, color:"#5c5c5c", textTransform:"uppercase", letterSpacing:"0.1em" }}>Experience</div>
                <div style={{ fontSize:11, fontWeight:600, color:"#333", marginTop:4 }}>TechCorp · 2021 – now</div>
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
                <div style={{ fontSize:11, fontWeight:600, color:"#333", marginTop:4 }}>B.S. Computer Science</div>
              </Layer>
            </motion.div>

            {/* match card swings in once the skills are lifted */}
            <motion.div style={{ position:"absolute", right:0, top:60, width:240, background:"#fff", borderRadius:16, padding:20, border:"1px solid rgba(0,0,0,0.06)", boxShadow:"0 24px 60px rgba(40,20,80,0.16), 0 4px 14px rgba(0,0,0,0.06)", transformOrigin:"100% 50%", transform:cardTransform, opacity:cardOpacity }}>
              <div style={{ fontSize:14, fontWeight:700, color:"#111" }}>ML Engineer · Match</div>
              <div style={{ position:"relative", width:110, height:110, margin:"14px auto 12px" }}>
                <svg width="110" height="110" viewBox="0 0 100 100" style={{ transform:"rotate(-90deg)" }}>
                  <circle cx="50" cy="50" r="42" fill="none" stroke="#ececec" strokeWidth="8"/>
                  <motion.circle cx="50" cy="50" r="42" fill="none" stroke="#B83E17" strokeWidth="8" strokeLinecap="round" strokeDasharray={RING_C} style={{ strokeDashoffset:ringOffset }}/>
                </svg>
                <motion.span style={{ position:"absolute", inset:0, display:"flex", alignItems:"center", justifyContent:"center", fontSize:26, fontWeight:800, color:"#111", fontVariantNumeric:"tabular-nums" }}>{scoreText}</motion.span>
              </div>
              <div style={{ display:"flex", flexWrap:"wrap", gap:5 }}>
                {RESUME_SKILLS.filter(s => s.hit).map(s => <P key={s.l} bg="#fff4ef" c="#B83E17" b="1px solid rgba(184,62,23,0.25)" fs={11}>{s.l}</P>)}
              </div>
              <div style={{ fontSize:12, color:"#5c5c5c", marginTop:10 }}>Missing: <span style={{ color:"#111", fontWeight:600 }}>Kubernetes</span></div>
            </motion.div>
          </div>

        </div>
      </div>
    </section>
  );
}

export default function LandingPage() {
  const heroRef = useRef(null);
  const heroInView = useInView(heroRef, { once:true });

  return (
    <div style={{width:"100%",position:"relative",overflowX:"clip",fontFamily:"'Inter',sans-serif",background:"radial-gradient(ellipse at top left,rgba(255,220,200,0.6),transparent 50%),radial-gradient(ellipse at bottom right,rgba(155,142,196,0.3),transparent 50%),#f8f8fc"}}>

      <style>{responsiveCss}</style>
      {/* ════ HERO ════ */}
      <section ref={heroRef} className="lp-hero" style={{maxWidth:1200,margin:"0 auto",padding:"60px 40px 0",display:"flex",alignItems:"flex-start",gap:40,minHeight:"calc(100vh - 72px)",position:"relative",zIndex:10}}>
        {/* Left */}
        <motion.div className="lp-hero-copy" style={{width:"45%",flexShrink:0,paddingTop:60}} variants={stagger(0.1,0)} initial="hidden" animate={heroInView?"show":"hidden"}>
          <motion.h1 variants={fadeUp} style={{fontSize:"clamp(3rem,5vw,4.5rem)",fontWeight:800,color:"#1a1a1a",lineHeight:1.1,letterSpacing:"-0.03em",margin:"0 0 0"}}>Hiring, without<br/>the guesswork.</motion.h1>
          <motion.p variants={fadeUp} style={{fontSize:16,color:"rgba(0,0,0,0.66)",lineHeight:1.7,maxWidth:420,marginTop:20}}>Transform your recruitment process with intelligent models that understand skills, experience, and candidate potential.</motion.p>
          <motion.div variants={fadeUp} style={{display:"flex",gap:12,marginTop:36}}>
            <motion.div whileHover={{scale:1.02,boxShadow:"0 8px 24px rgba(0,0,0,0.2)"}} whileTap={{scale:0.98}}>
              <Link to="/register" style={{display:"inline-flex",alignItems:"center",gap:8,background:"#1a1a1a",color:"#fff",borderRadius:8,padding:"14px 28px",fontSize:15,fontWeight:600,textDecoration:"none",border:"none"}}>Get Started →</Link>
            </motion.div>
            <motion.div whileHover={{borderColor:"rgba(0,0,0,0.5)"}}>
              <Link to="/login" style={{display:"inline-flex",alignItems:"center",background:"transparent",border:"1.5px solid rgba(0,0,0,0.2)",color:"rgba(0,0,0,0.75)",borderRadius:8,padding:"14px 28px",fontSize:15,fontWeight:500,textDecoration:"none"}}>Sign In</Link>
            </motion.div>
          </motion.div>
        </motion.div>

        {/* Right */}
        <div className="lp-hero-art" aria-hidden="true" style={{flex:1,position:"relative",height:520,marginTop:10}}>
          {/* Card 1 — Match Score */}
          <motion.div initial={{opacity:0,x:-40,y:20}} animate={heroInView?{opacity:1,x:0,y:0}:{}} transition={{duration:0.8,ease:[0.16,1,0.3,1]}}
            className="lp-card-match" style={{...glass,position:"absolute",left:0,top:20,width:260,padding:20,willChange:"transform",transform:"perspective(1000px) rotateY(-8deg) rotateX(3deg)",zIndex:10}}>
            <motion.div animate={{y:[0,-12,0]}} transition={{duration:4,repeat:Infinity,ease:"easeInOut"}} whileHover={{rotateY:"-4deg",rotateX:"1deg",scale:1.02}}>
              <p style={{fontSize:15,fontWeight:700,color:"#1a1a1a",margin:"0 0 4px"}}>Match Score</p>
              <Donut/>
              <p style={{fontSize:11,fontWeight:700,color:"rgba(0,0,0,0.58)",textTransform:"uppercase",letterSpacing:"0.07em",margin:"16px 0 8px"}}>Skills tags</p>
              <motion.div style={{display:"flex",flexWrap:"wrap",gap:6}} variants={stagger(0.08,0.8)} initial="hidden" animate={heroInView?"show":"hidden"}>
                <motion.span variants={scalePop}><P bg="#1a1a1a" c="#fff" b="none" fw={600}>Python</P></motion.span>
                <motion.span variants={scalePop}><P>Machine Learning</P></motion.span>
                <motion.span variants={scalePop}><P>Strategic Planning</P></motion.span>
                <motion.span variants={scalePop}><P>Strategic Planning</P></motion.span>
              </motion.div>
              <span style={{fontSize:12,color:"rgba(0,0,0,0.58)",marginTop:6,display:"block"}}>More</span>
            </motion.div>
          </motion.div>

          {/* Card 2 — Resume Parsing */}
          <motion.div initial={{opacity:0,x:40,y:20}} animate={heroInView?{opacity:1,x:0,y:0}:{}} transition={{duration:0.8,delay:0.15,ease:[0.16,1,0.3,1]}}
            className="lp-card-parse" style={{...glass,position:"absolute",right:0,top:40,width:300,willChange:"transform",transform:"perspective(1000px) rotateY(6deg) rotateX(2deg)",zIndex:5}}>
            <motion.div animate={{y:[0,-8,0]}} transition={{duration:5,repeat:Infinity,ease:"easeInOut",delay:0.5}}>
              <div style={{padding:"14px 16px 8px",borderBottom:"1px solid rgba(0,0,0,0.06)"}}>
                <p style={{fontSize:14,fontWeight:700,color:"#1a1a1a",margin:0}}>Resume Parsing Visualization</p>
              </div>
              <div style={{padding:"10px 16px",display:"flex",flexWrap:"wrap",gap:"4px 6px",alignItems:"center"}}>
                <span style={{fontSize:11,color:"rgba(0,0,0,0.6)"}}>Keyword</span>
                <P bg="var(--primary-ink)" c="#fff" b="none" fw={700} fs={11}>Machine Learning</P>
                <span style={{fontSize:11,color:"rgba(0,0,0,0.6)"}}>Personalization</span>
                <span style={{fontSize:11,color:"rgba(0,0,0,0.6)"}}>Correlations &amp; development</span>
                <span style={{fontSize:11,color:"rgba(0,0,0,0.6)"}}>Company experience</span>
                <P bg="var(--lilac-dark)" c="#fff" b="none" fw={600} fs={11}>Python</P>
                <span style={{fontSize:11,color:"rgba(0,0,0,0.6)"}}>Machine Keywords</span>
                <P bg="var(--primary-ink)" c="#fff" b="none" fw={600} fs={11}>Strategic Planning</P>
                <span style={{fontSize:11,color:"rgba(0,0,0,0.6)"}}>Statement operators &amp; learning</span>
                <P bg="#1a1a1a" c="#fff" b="none" fw={600} fs={11}>Strategic Planning</P>
                <span style={{fontSize:11,color:"rgba(0,0,0,0.6)"}}>Concurrent growth</span>
                <span style={{fontSize:11,color:"rgba(0,0,0,0.6)"}}>Model-driven computing</span>
              </div>
              <div style={{padding:"8px 16px 14px",borderTop:"1px solid rgba(0,0,0,0.06)"}}>
                <p style={{fontSize:13,fontWeight:700,color:"#1a1a1a",margin:"0 0 6px"}}>Skills</p>
                <div style={{display:"flex",flexWrap:"wrap",gap:6}}>
                  {["Python","Machine Learning","PyTorch","Deep Learning","NLP","Strategic Forecasting","Data Science","Encoding"].map((t,i)=>(
                    <span key={i} style={{padding:"3px 8px",borderRadius:6,fontSize:11,border:"1px solid rgba(0,0,0,0.12)",color:"rgba(0,0,0,0.65)"}}>{t}</span>
                  ))}
                </div>
              </div>
            </motion.div>
          </motion.div>
        </div>
      </section>

      {/* ════ SECTION 2 ════ */}
      <Section2/>

      {/* ════ FEATURES ════ */}
      <section className="lp-section" style={{maxWidth:1200,margin:"0 auto",padding:"60px 40px 80px",position:"relative",zIndex:10}}>
        <h2 style={{fontSize:40,fontWeight:800,color:"#111",lineHeight:1.1,margin:"0 0 40px",letterSpacing:"-0.03em"}}>Built for precision.</h2>
        <div className="lp-grid" style={{display:"grid",gridTemplateColumns:"repeat(3,1fr)",gap:16}}>
          {[
            {t:"Resume Skill Extraction",d:"AI-powered analysis that automatically extracts and categorizes skills from resumes with high accuracy."},
            {t:"AI Candidate Ranking",d:"Ranks applicants by semantic similarity to the job description plus a weighted match on required skills."},
            {t:"AI Resume Feedback",d:"Section-by-section scores, rewritten bullet points and ATS tips, tailored to the job you target."},
            {t:"Skill Gap Analysis",d:"Identify missing skills and get personalized learning recommendations for career growth."},
            {t:"Reads Scanned Resumes",d:"Image-only PDFs fall back to OCR, so scanned and photographed resumes are analysed too."},
            {t:"Live Job Search",d:"Pulls current openings from Remotive, Himalayas, Jobicy and Adzuna and ranks them against your resume."},
          ].map((f,i)=>(
            <motion.div key={i} initial={{y:20}} whileInView={{y:0}} viewport={{once:true,margin:"-50px"}} transition={{duration:0.5,delay:i*0.08}}
              whileHover={{y:-4,boxShadow:"0 12px 40px rgba(0,0,0,0.1)"}}
              style={{background:"rgba(255,255,255,0.72)",backdropFilter:"blur(16px)",border:"1px solid rgba(255,255,255,0.5)",boxShadow:"0 8px 32px rgba(0,0,0,0.08)",padding:"24px 20px",borderRadius:14,cursor:"default",transition:"box-shadow 0.3s"}}>
              <h3 style={{fontSize:15,fontWeight:700,color:"#111",margin:"0 0 6px"}}>{f.t}</h3>
              <p style={{fontSize:12,color:"#666",lineHeight:1.6,margin:0}}>{f.d}</p>
            </motion.div>
          ))}
        </div>
      </section>

      {/* ════ HOW IT WORKS ════ */}
      <section className="lp-section" style={{maxWidth:1200,margin:"0 auto",padding:"0 40px 80px",position:"relative",zIndex:10}}>
        <h2 style={{fontSize:40,fontWeight:800,color:"#111",lineHeight:1.1,margin:"0 0 40px",letterSpacing:"-0.03em"}}>How it works</h2>
        <div className="lp-grid" style={{display:"grid",gridTemplateColumns:"repeat(3,1fr)",gap:20}}>
          {[
            {n:"01",t:"Upload Resume",d:"Candidates upload their resumes in PDF format."},
            {n:"02",t:"AI Analysis",d:"Our NLP pipeline extracts skills and analyzes experience."},
            {n:"03",t:"Get Matched",d:"Find the perfect job or ideal candidates instantly."},
          ].map((s,i)=>(
            <motion.div key={i} initial={{y:20}} whileInView={{y:0}} viewport={{once:true}} transition={{duration:0.5,delay:i*0.1}}
              style={{background:"rgba(255,255,255,0.72)",backdropFilter:"blur(16px)",border:"1px solid rgba(255,255,255,0.5)",boxShadow:"0 8px 32px rgba(0,0,0,0.08)",padding:"28px 20px",borderRadius:14,textAlign:"center"}}>
              <span style={{display:"inline-flex",alignItems:"center",justifyContent:"center",width:44,height:44,borderRadius:10,background:"#1a1a1a",color:"#fff",fontSize:15,fontWeight:700,marginBottom:14}}>{s.n}</span>
              <h3 style={{fontSize:15,fontWeight:700,color:"#111",margin:"0 0 6px"}}>{s.t}</h3>
              <p style={{fontSize:12,color:"#666",lineHeight:1.6,margin:0}}>{s.d}</p>
            </motion.div>
          ))}
        </div>
      </section>

      {/* ════ CTA ════ */}
      <section className="lp-section" style={{maxWidth:1200,margin:"0 auto",padding:"0 40px 80px",position:"relative",zIndex:10}}>
        <motion.div initial={{y:24}} whileInView={{y:0}} viewport={{once:true}} transition={{duration:0.6}}
          className="lp-cta" style={{padding:"56px 40px",borderRadius:20,textAlign:"center",background:"rgba(17,17,17,0.95)",border:"1px solid rgba(255,255,255,0.08)",boxShadow:"0 20px 60px rgba(0,0,0,0.2)"}}>
          <h2 style={{fontSize:32,fontWeight:800,color:"#fff",margin:"0 0 10px"}}>Ready to transform your hiring?</h2>
          <p style={{fontSize:14,color:"rgba(255,255,255,0.72)",maxWidth:440,margin:"0 auto 24px"}}>Post a job or upload a resume and see ranked, explained matches in minutes.</p>
          <Link to="/register" style={{display:"inline-flex",alignItems:"center",gap:8,background:"#fff",color:"#111",borderRadius:8,padding:"12px 24px",fontSize:13,fontWeight:600,textDecoration:"none"}}>Get Started Free →</Link>
        </motion.div>
      </section>

      {/* ════ FOOTER ════ */}
      <footer className="lp-section" style={{maxWidth:1200,margin:"0 auto",padding:"32px 40px 24px",position:"relative",zIndex:10,borderTop:"1px solid rgba(0,0,0,0.06)"}}>
        <div style={{display:"flex",justifyContent:"space-between",alignItems:"flex-start",flexWrap:"wrap",gap:24,marginBottom:24}}>
          <div><span style={{fontSize:15,fontWeight:700,color:"#111"}}>IntelliHire</span><p style={{fontSize:12,color:"#4f4f4f",maxWidth:220,margin:"6px 0 0"}}>AI-powered recruitment platform for modern hiring teams.</p></div>
          <div style={{display:"flex",gap:40}}>
            {[{h:"Product",l:["Features","Pricing"]},{h:"Company",l:["About","Contact"]}].map((c,i)=>(<div key={i}><h4 style={{fontSize:11,fontWeight:600,color:"#111",margin:"0 0 6px"}}>{c.h}</h4>{c.l.map((x,j)=><a key={j} href="/" style={{display:"block",fontSize:12,color:"#4f4f4f",textDecoration:"none",marginBottom:3}}>{x}</a>)}</div>))}
          </div>
        </div>
        <p style={{fontSize:11,color:"#555",textAlign:"center",margin:0}}>© 2026 IntelliHire. All rights reserved.</p>
      </footer>
    </div>
  );
}
