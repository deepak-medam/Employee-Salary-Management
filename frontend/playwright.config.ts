import { defineConfig, devices } from "@playwright/test";

// Runs against the dev server (npm run dev) and backend. PLAYWRIGHT_CHANNEL can pick an installed
// browser such as "msedge" or "chrome" instead of Playwright's own Chromium.
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    channel: process.env.PLAYWRIGHT_CHANNEL,
    viewport: { width: 1440, height: 1000 },
    baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:5173",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
