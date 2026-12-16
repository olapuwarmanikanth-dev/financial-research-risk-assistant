import { defineConfig, devices } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

/**
 * End-to-end tests run the real API against a dedicated PostgreSQL database (E2E_DATABASE_URL, or
 * backend/.e2e-db-url locally). The server command resets it and runs the offline demo on the
 * committed synthetic sample (seed 7), so the figures asserted here match docs/sample-report.md.
 */
const backendDir = path.resolve(import.meta.dirname, "../backend");
const python =
  process.env.E2E_PYTHON ??
  path.join(backendDir, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const urlFile = path.join(backendDir, ".e2e-db-url");
const databaseUrl =
  process.env.E2E_DATABASE_URL ?? (existsSync(urlFile) ? readFileSync(urlFile, "utf8").trim() : "");

if (!databaseUrl || !/_e2e$/.test(databaseUrl.split("/").pop() ?? "")) {
  throw new Error("Set E2E_DATABASE_URL to a dedicated database whose name ends in _e2e.");
}

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: "http://localhost:5173", trace: "retain-on-failure", acceptDownloads: true },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } }, grepInvert: /@mobile/ },
    { name: "mobile", use: { ...devices["Pixel 7"] }, grep: /@mobile/, dependencies: ["desktop"] },
  ],
  webServer: [
    {
      command: `"${python}" -m finrisk.cli reset-db --yes && "${python}" -m finrisk.cli demo && "${python}" -m uvicorn finrisk.api:app --port 8000`,
      cwd: backendDir,
      url: "http://localhost:8000/api/v1/health",
      env: { DATABASE_URL: databaseUrl, CORS_ORIGINS: '["http://localhost:5173"]', LLM_PROVIDER: "none" },
      reuseExistingServer: false,
      timeout: 300_000,
    },
    { command: "npm run dev -- --strictPort", url: "http://localhost:5173", reuseExistingServer: false, timeout: 60_000 },
  ],
});
