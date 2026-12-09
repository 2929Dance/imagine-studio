import { defineConfig, devices } from '@playwright/test'

const baseURL = process.env.INTRO_BASE_URL ?? 'http://127.0.0.1:5173'
const jobTimeout = Number(process.env.INTRO_JOB_TIMEOUT_MS ?? 30 * 60 * 1000)
// Prefer installed Google Chrome when set (needs M153+ for tab audio). Else bundled Chromium.
const channel = process.env.INTRO_BROWSER_CHANNEL // e.g. 'chrome'

const width = Number(process.env.INTRO_CAPTURE_WIDTH ?? 1920)
const height = Number(process.env.INTRO_CAPTURE_HEIGHT ?? 1080)
const scale = Number(process.env.INTRO_DEVICE_SCALE ?? 1)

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
    // Explicit size — do not inherit devices['Desktop Chrome'] 1280×720.
    viewport: { width, height },
    deviceScaleFactor: Number.isFinite(scale) && scale > 0 ? scale : 1,
    locale: 'en-US',
    colorScheme: 'dark',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // Built-in recordVideo cannot capture audio (ffmpeg -an). Tab MP4 comes from fixtures.ts.
    video: 'off',
    actionTimeout: 30_000,
    navigationTimeout: 60_000,
    userAgent: devices['Desktop Chrome'].userAgent,
    ...(channel ? { channel: channel as 'chrome' } : {}),
    launchOptions: {
      // Playwright mutes Chromium by default; drop that so tab audio can be recorded.
      ignoreDefaultArgs: ['--mute-audio'],
    },
  },
  projects: [{ name: 'chromium' }],
})
