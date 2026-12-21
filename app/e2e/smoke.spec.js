import { test, expect } from "@playwright/test";

// Sign-up needs an emailed link, so the account is made directly in the database (see the e2e job in ci.yml).
const EMAIL = process.env.E2E_EMAIL || "e2e@test.dev";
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

test("candidate uploads a resume, sees skills, tracks a job, moves it, and sees what a new resume changed", async ({ page, browser }) => {
  await page.goto("/login");
  await page.getByLabel("Email Address").fill(EMAIL);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.locator("form.auth-form button[type=submit]").click();
  await expect(page).toHaveURL(/\/candidate/);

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
