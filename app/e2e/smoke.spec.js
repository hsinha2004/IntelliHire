import { test, expect } from "@playwright/test";

// Sign-up needs an emailed link, so the accounts are made directly in the database (see the e2e job in ci.yml).
const EMAIL = process.env.E2E_EMAIL || "e2e@test.dev";
const RECRUITER = process.env.E2E_RECRUITER || "e2e.rec@test.dev";
const PASSWORD = process.env.E2E_PASSWORD || "secret123";
const JOB = "Backend Engineer";

/** A real PDF resume, printed by the browser itself. */
async function resumePdf(browser, skills) {
  const printer = await browser.newPage();
  await printer.setContent(`<h1>Jane Doe</h1><p>Backend Engineer.</p><h2>Skills</h2><p>${skills}</p>
    <h2>Experience</h2><p>Built ${skills} services for a student project.</p>`);
  const pdf = await printer.pdf();
  await printer.close();
  return { name: "cv.pdf", mimeType: "application/pdf", buffer: pdf };
}

async function signIn(page, email) {
  await page.goto("/login");
  await page.getByLabel("Email Address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.locator("form.auth-form button[type=submit]").click();
  await expect(page).toHaveURL(/\/(candidate|recruiter)/);
}

test("candidate uploads a resume, sees skills, tracks a job, moves it, and sees what a new resume changed", async ({ page, browser }) => {
  await signIn(page, EMAIL);

  // Upload: lands on Skills with what was found
  await page.getByRole("tab", { name: "Resume" }).click();
  await page.setInputFiles("#resume-input", await resumePdf(browser, "Python, Docker"));
  await expect(page.getByRole("heading", { name: "Found in your resume" })).toBeVisible();
  await expect(page.locator("section[aria-labelledby=found-h]")).toContainText("Python");

  // Track a job by hand; it gets a match score
  await page.getByRole("tab", { name: "Tracker" }).click();
  await page.getByRole("button", { name: "Add job" }).click();
  await page.getByLabel("Job title").fill(JOB);
  await page.getByLabel("Company").fill("Acme");
  await page.getByLabel("Job description").fill("We are hiring a backend engineer to build Python APIs with Docker, PostgreSQL and Kubernetes on AWS.");
  await page.getByRole("button", { name: "Add to tracker" }).click();
  await expect(page.getByRole("button", { name: new RegExp(JOB) })).toBeVisible();

  // Move it to Applied; it stays there after a reload
  const stage = page.getByRole("combobox", { name: `Stage of ${JOB}` });
  await stage.selectOption("applied");
  await expect(stage).toHaveValue("applied");
  await page.waitForLoadState("networkidle");
  await page.reload();
  await page.getByRole("tab", { name: "Tracker" }).click();
  await expect(page.getByRole("combobox", { name: `Stage of ${JOB}` })).toHaveValue("applied");

  // A stronger resume: the Skills page says how it moved the tracked job
  await page.getByRole("tab", { name: "Resume" }).click();
  await page.setInputFiles("#resume-input", await resumePdf(browser, "Python, Docker, PostgreSQL, Kubernetes, AWS"));
  const changed = page.locator("section[aria-labelledby=moved-h]");
  await expect(changed).toContainText(JOB);
  await expect(changed).toContainText(/Up on 1/);
});

test("recruiter posts a job, rejects an applicant, undoes it, and they write to each other", async ({ page: recruiter, browser }) => {
  const title = `Python Developer ${Date.now()}`; // its own job on every run
  await signIn(recruiter, RECRUITER);
  await recruiter.getByRole("button", { name: "Post a job" }).click();
  await recruiter.getByLabel("Job title").fill(title);
  await recruiter.getByLabel("Company").fill("Acme");
  await recruiter.getByLabel("Description").fill("Build Python APIs with Docker and PostgreSQL.");
  await recruiter.getByRole("button", { name: "Post job" }).click();
  const posting = recruiter.getByRole("button", { name: `${title} at Acme: open ranked applicants` });
  await expect(posting).toBeVisible();

  // Somebody applies
  const candidate = await browser.newPage();
  await signIn(candidate, EMAIL);
  await candidate.getByRole("tab", { name: "Resume" }).click();
  await candidate.setInputFiles("#resume-input", await resumePdf(browser, "Python, Docker"));
  await expect(candidate.getByRole("heading", { name: "Found in your resume" })).toBeVisible();
  await candidate.getByRole("tab", { name: "Jobs" }).click();
  await candidate.getByRole("button", { name: new RegExp(title) }).click();
  await candidate.getByRole("button", { name: "Apply with this resume" }).click();
  await expect(candidate.getByRole("button", { name: /Withdraw/ })).toBeVisible();

  // Reject, then Undo before the email goes out
  await posting.click();
  const filter = (name) => recruiter.getByRole("group", { name: "Show status" }).getByRole("button", { name });
  await recruiter.getByRole("button", { name: /^Reject E2E candidate/ }).first().click();
  await expect(filter("Rejected")).toHaveText("Rejected1");
  await recruiter.getByRole("button", { name: "Undo" }).click();
  await expect(filter("Rejected")).toHaveText("Rejected0");
  await expect(filter("Pending")).toHaveText("Pending1");

  // A message there and an answer back
  await recruiter.getByRole("button", { name: /^Message E2E candidate/ }).first().click();
  await recruiter.getByLabel("Message to E2E candidate").fill("Free on Tuesday?");
  await recruiter.getByRole("button", { name: "Send", exact: true }).click();
  await expect(recruiter.getByRole("list", { name: "Messages with E2E candidate" })).toContainText("Free on Tuesday?");
  await candidate.getByRole("tab", { name: "Tracker" }).click();
  await candidate.getByRole("button", { name: new RegExp(`${title}.*1 new message`) }).click();
  await candidate.getByLabel("Your reply").fill("Yes, at 10");
  await candidate.getByRole("button", { name: "Send", exact: true }).click();
  await expect(candidate.getByRole("list", { name: "Messages with Recruiter" })).toContainText("Yes, at 10");
  await recruiter.getByRole("tab", { name: "Job postings" }).click();
  await expect(posting).toContainText("1 new reply");
});
