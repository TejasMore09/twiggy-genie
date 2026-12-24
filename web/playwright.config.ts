import { defineConfig } from "@playwright/test";

const PORT = 3100;

/** Tests of the built site in a real browser. The API is played by e2e/api.ts. */
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? "github" : "line",
  use: {
    baseURL: `http://localhost:${PORT}`,
    // The Chrome that is already installed, on our computers and on GitHub's.
    channel: "chrome",
    trace: "retain-on-failure",
  },
  webServer: {
    command: `npm run start -- -p ${PORT}`,
    url: `http://localhost:${PORT}`,
    reuseExistingServer: !process.env.CI,
  },
});
