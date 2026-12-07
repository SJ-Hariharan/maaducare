import { defineConfig, devices } from '@playwright/test'

// Requires: API on :8000, worker running, and `npm run dev` on :5173 (docs/TEST_PLAN.md).
export default defineConfig({
  testDir: './e2e',
  timeout: 120_000,
  // All specs share one local API + worker + Vite dev server; more parallel browsers just starve them.
  workers: 2,
  use: { baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5173', trace: 'retain-on-failure' },
  projects: [{ name: 'mobile-chrome', use: { ...devices['Pixel 7']} }],
})
