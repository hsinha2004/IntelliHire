import React, { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";

// Plain-English Terms and Privacy Policy (IT Act 2000 §43A, SPDI Rules 2011, Intermediary Rules 2021, DPDP Act 2023).
const UPDATED = "24 December 2026";
const OFFICER = "Harsh Sinha";
const OFFICER_EMAIL = "harshsinha2911@gmail.com";

const contact = <a href={`mailto:${OFFICER_EMAIL}`}>{OFFICER_EMAIL}</a>;

const privacy = (
  <>
    <h1>Privacy Policy</h1>
    <p className="lg-meta">Last updated {UPDATED}</p>
    <p>IntelliHire is a free student project that matches resumes to jobs. This page explains what personal data it keeps, why, and how you can see, correct or delete it. It is written to meet the Information Technology Act, 2000, the SPDI Rules, 2011, and the Digital Personal Data Protection Act, 2023.</p>

    <h2>What we collect</h2>
    <ul>
      <li><b>Account:</b> your name, email and role. Your password is stored only as a salted hash, never as text. If you use Google sign-in we keep your Google account ID, not your Google password. When you sign up we email you a link; until you use it we keep only your email, name and role, for at most 24 hours.</li>
      <li><b>Resumes:</b> the PDFs you upload, the text read from them, and the skills found in that text.</li>
      <li><b>GitHub, if you link it:</b> your GitHub username and, from your own public repositories, how many use each language or topic. Unlink it on the Skills page to delete this.</li>
      <li><b>Your activity:</b> jobs you track with their stages, notes and interview dates, the resumes and cover letters the AI tailored for them, your practice interview answers with their feedback, applications you send to posted jobs, messages between you and recruiters, which resume is in use, the country you last searched jobs in, skills you mark as learned, and your email choices.</li>
      <li><b>Daily limits:</b> how many AI requests, job searches, messages, password tries, GitHub links and email changes your account made today, and how many AI requests, uploads and account emails came from your network (IP address). These counts are deleted after 2 days.</li>
      <li><b>Recruiters:</b> the job postings you create, your decisions on applicants, when you made them, and private notes you write on applicants. Notes are deleted with the job.</li>
      <li><b>CVs added by recruiters:</b> a recruiter can add CVs of people who applied to them elsewhere, after confirming those people agreed. We keep these CVs, their text and skills until the recruiter deletes the CV or the job. If your CV was added this way and you want it removed, write to the Grievance Officer below.</li>
      <li><b>Server logs:</b> IP address, time and page requested, kept for security and debugging.</li>
    </ul>

    <h2>Why we use it</h2>
    <p>Only to run the service: to sign you in, match your resume to jobs, show skill gaps and learning plans, give AI feedback, track your applications, email you when you apply to a job posted here, when the recruiter shortlists, accepts or rejects you and the day before an interview you noted, email recruiters a regular summary of their jobs (you can turn these off on the account page), pass messages between recruiters and candidates, and send the weekly job email if you turned it on. We do not sell your data or show ads. We do not train AI models on your resume or anything you write; see Google Gemini below for what Google may do.</p>
    <p>We may learn one thing from use: how much each part of the match score should count. For that we compare the points of applicants' scores (skills, fit, title, level and years) with the recruiter's decision to shortlist, accept or reject. This uses only applications decided from 25 December 2026, and no names, resume text or notes. The result is one set of numbers for everybody, and it never decides about a person.</p>

    <h2>Who else receives it</h2>
    <ul>
      <li><b>Google Gemini</b> receives your resume text and the job's text when you ask for an AI review, a tailored resume or a mock interview (with your answers), and only a skill name when you ask for a study plan. IntelliHire uses Gemini's free tier, under which Google may use what it receives to improve its products, and people at Google may read it. If you do not want that, do not use the AI features; matching and everything else work without them.</li>
      <li><b>Google Fonts</b> sends the site's fonts, so Google sees your IP address when a page loads.</li>
      <li><b>Google sign-in:</b> its button is loaded from Google on the sign-in and sign-up pages, so Google sees your IP address there, and your sign-in request if you choose "Continue with Google".</li>
      <li><b>Job sources</b> (Himalayas and Jobicy) receive only skill keywords and a location to search for jobs, never your name, email or resume.</li>
      <li><b>GitHub</b> receives the username you link, when we read its public repositories.</li>
      <li><b>Recruiters</b> on IntelliHire see your name, resume, skills and match score only for jobs you apply to. Their summary email has numbers only, never your name. They can send you a message, which we keep on the site and also email to you, and you can answer it on the site; they don't see your email address. They can also keep private notes on your application, which are not shown to you.</li>
      <li><b>Brevo</b> delivers our emails, so it receives your email address and the text of each email we send you, including messages recruiters write to you.</li>
      <li><b>Hosting:</b> the database runs on MongoDB Atlas and the server on Amazon Web Services in Sydney, Australia, so your data is stored outside India.</li>
    </ul>
    <p>We share data with the police or courts only when Indian law requires it.</p>

    <h2>How long we keep it</h2>
    <p>Until you delete your account. Account → Delete account removes your profile, resumes and their files, AI feedback, tracked jobs, applications and, for recruiters, job postings, and the messages of all of these, straight away. Deleting a job deletes its messages, and deleting a single resume deletes its file, text and AI feedback. Nightly backups that still hold it are deleted within 7 days. Server logs are kept only as long as needed for security and debugging.</p>

    <h2>Your rights</h2>
    <ul>
      <li><b>See and correct:</b> your account page shows your details, and you can change your name, email and password there. A new resume does not replace the old one: we keep up to 20 until you delete them.</li>
      <li><b>Delete:</b> delete single resumes, or your whole account, at any time from the dashboard and account page.</li>
      <li><b>Withdraw consent:</b> deleting your account withdraws it. Turn off the weekly email, the emails about applications and the recruiter summary on the account page, or with the link in each email.</li>
      <li><b>Complain:</b> write to the Grievance Officer below. If you are not satisfied, you may complain to the Data Protection Board of India.</li>
    </ul>

    <h2>Security</h2>
    <p>The site runs only over HTTPS, passwords are hashed, sign-in tokens are signed and expire after 7 days, and changing your password signs out other devices. No system is perfectly safe. If a breach affects your data we will tell you and the authorities as the law requires.</p>

    <h2>Age</h2>
    <p>You must be 18 or older to use IntelliHire.</p>

    <h2>Cookies</h2>
    <p>We use no tracking or advertising cookies. Your browser keeps your sign-in and theme choice in local storage. Google's sign-in button may set its own cookies when you use it.</p>

    <h2 id="grievance">Grievance Officer</h2>
    <p>{OFFICER}<br />Email: {contact}</p>
    <p>We acknowledge complaints within 24 hours and resolve them within 15 days. Requests about your personal data are answered within 30 days.</p>

    <h2>Changes</h2>
    <p>If this policy changes we update the date above.</p>
  </>
);

const terms = (
  <>
    <h1>Terms of Service</h1>
    <p className="lg-meta">Last updated {UPDATED}</p>
    <p>By creating an account or signing in with Google you agree to these terms and to the <Link to="/privacy">Privacy Policy</Link>. If you do not agree, please do not use IntelliHire.</p>

    <h2>The service</h2>
    <p>IntelliHire is a free student project run by {OFFICER}. It is provided "as is", without any promise that it will always be available, error-free or kept running. Features may change or stop at any time.</p>

    <h2>Scores and AI feedback are suggestions</h2>
    <p>Match scores, skill gaps, learning plans and AI reviews are made automatically and can be wrong. They are not career advice and not a hiring decision. Recruiters decide on applicants themselves.</p>

    <h2>Your account</h2>
    <ul>
      <li>You must be 18 or older and give true information.</li>
      <li>Keep your password safe. You are responsible for what happens on your account.</li>
      <li>You may delete your account at any time from the account page.</li>
    </ul>

    <h2>Candidates</h2>
    <p>Upload only your own resume. Do not upload anyone else's personal data, false details, or files with viruses.</p>

    <h2>Recruiters</h2>
    <ul>
      <li>Post only real jobs you are allowed to hire for, with honest details.</li>
      <li>Never ask candidates for money, fees or deposits.</li>
      <li>No discriminatory, misleading, obscene or unlawful content, and nothing that breaks Rule 3(1)(b) of the IT (Intermediary Guidelines) Rules, 2021.</li>
      <li>Use candidate data only to consider them for the job they applied to.</li>
      <li>Message candidates only about their application: no spam, no advertising, and never ask for payment or passwords.</li>
      <li>Add someone's CV only if they agreed to share it with you, and delete each CV when you no longer need it, or when that person asks.</li>
      <li>Recruiter accounts need approval before they can post jobs or add CVs.</li>
    </ul>

    <h2>Jobs from other sites</h2>
    <p>The "From job sites" part of the Jobs tab shows listings from third-party job sites. We do not check or vouch for them; apply on their sites at your own judgement.</p>

    <h2>Not allowed</h2>
    <p>Scraping or bulk downloading, trying to break or overload the service, getting into other people's accounts, and using IntelliHire for anything illegal.</p>

    <h2>Removing content and accounts</h2>
    <p>We may remove content or suspend accounts that break these terms or the law, and we remove unlawful content when told to by a court or the government.</p>

    <h2>Complaints</h2>
    <p>Report content or raise any complaint with the Grievance Officer, {OFFICER}, at {contact}. We acknowledge within 24 hours and resolve within 15 days.</p>

    <h2>Liability</h2>
    <p>As far as the law allows, IntelliHire and its maker are not liable for any loss from using the service, including missed jobs, hiring decisions, or lost data. Nothing here limits rights you have under Indian law that cannot be limited.</p>

    <h2>Law</h2>
    <p>These terms are governed by the laws of India, and disputes go to the courts of India.</p>

    <h2>Changes</h2>
    <p>We may update these terms and will change the date above. Using IntelliHire after a change means you accept it.</p>
  </>
);

export default function Legal({ doc }) {
  const { hash } = useLocation();
  // The router does not scroll to #grievance on its own.
  useEffect(() => {
    const el = hash && document.getElementById(hash.slice(1));
    if (el) el.scrollIntoView(); else window.scrollTo(0, 0);
  }, [doc, hash]);
  return (
    <div className="lg">
      {doc === "terms" ? terms : privacy}
      <p className="lg-foot"><Link to="/terms">Terms</Link> · <Link to="/privacy">Privacy</Link> · <Link to="/">Home</Link></p>
      <style>{`
        .lg { max-width: 760px; margin: 0 auto; padding: 40px 24px 64px; color: var(--cc-ink-2); line-height: 1.65; font-size: var(--fs-md); }
        .lg h1 { color: var(--cc-ink); font-size: clamp(2rem, 4vw, 2.6rem); margin: 0; letter-spacing: -0.02em; }
        .lg h2 { color: var(--cc-ink); font-size: var(--fs-lg); margin: 32px 0 8px; scroll-margin-top: 90px; }
        .lg ul { padding-left: 20px; margin: 0; display: grid; gap: 6px; }
        .lg a { color: var(--cc-ink); text-decoration: underline; overflow-wrap: anywhere; }
        .lg-meta { color: var(--cc-muted); font-size: 14px; margin: 6px 0 24px; }
        .lg-foot { border-top: 1px solid var(--cc-line); margin-top: 40px; padding-top: 18px; font-size: 14px; }
      `}</style>
    </div>
  );
}
