import { defineConfig } from "@playwright/test";

// Smoke tests of the candidate's and the recruiter's core loop in a real browser, against a real API on :8001 (CI's e2e job starts it).
export default defineConfig({
  testDir: "e2e",
  timeout: 180_000, // the first upload loads the language model
  expect: { timeout: 30_000 },
  use: { baseURL: "http://localhost:4173", reducedMotion: "reduce", trace: "retain-on-failure" },
  webServer: {
    command: "npm run build && npx vite preview --port 4173 --strictPort", // preview proxies /api like the dev server
    url: "http://localhost:4173",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
