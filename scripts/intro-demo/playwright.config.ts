import { defineConfig, devices } from '@playwright/test'

const baseURL = process.env.INTRO_BASE_URL ?? 'http://127.0.0.1:5173'
const jobTimeout = Number(process.env.INTRO_JOB_TIMEOUT_MS ?? 30 * 60 * 1000)

export default defineConfig({
  testDir: './flows',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: jobTimeout + 60_000,
  expect: { timeout: 30_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  outputDir: 'test-results',
  use: {
    baseURL,
    viewport: { width: 1440, height: 900 },
    locale: 'en-US',
    colorScheme: 'dark',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: {
      mode: 'on',
      size: { width: 1440, height: 900 },
    },
    actionTimeout: 30_000,
    navigationTimeout: 60_000,
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
