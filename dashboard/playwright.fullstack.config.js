import { defineConfig } from "@playwright/test";

const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;

export default defineConfig({
  testDir: "./e2e-fullstack",
  outputDir: "./test-results-fullstack",
  reporter: "line",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:4173",
    screenshot: "only-on-failure",
    launchOptions: executablePath
      ? { executablePath, args: ["--no-sandbox", "--disable-dev-shm-usage"] }
      : undefined,
  },
  webServer: [
    {
      command: "python -m trading_ai.delta_stream_service",
      cwd: "..",
      url: "http://127.0.0.1:8766/health",
      reuseExistingServer: true,
      timeout: 120_000,
      env: {
        ...process.env,
        LIVE_TRADING_ENABLED: "false",
        DELTA_ENVIRONMENT: "testnet",
      },
    },
    {
      command: "npm run dev -- --port 4173",
      url: "http://127.0.0.1:4173",
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
});
