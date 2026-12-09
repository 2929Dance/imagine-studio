import { test as base } from '@playwright/test'
import { captureSize, startTabRecording } from './record-tab'

type Fixtures = {
  /** MP4 path written when the test ends (viewport + tab audio). */
  tabRecordingPath: string
}

/**
 * Each test gets a Chromium tab recording with audio.
 * Requires Chromium/Chrome M153+ (`Page.startScreenRecording`).
 * Launch must drop `--mute-audio` (see playwright.config.ts).
 */
export const test = base.extend<Fixtures>({
  tabRecordingPath: async ({ page }, use, testInfo) => {
    const outputPath = testInfo.outputPath('capture.mp4')
    const size = captureSize()
    const rec = await startTabRecording(page, {
      outputPath,
      audio: true,
      maxWidth: size.maxWidth,
      maxHeight: size.maxHeight,
      frameRate: size.frameRate,
    })
    await use(outputPath)
    await rec.stop()
    await testInfo.attach('tab-capture', { path: outputPath, contentType: 'video/mp4' })
  },
})

export { expect } from '@playwright/test'
