import { expect, test } from '../fixtures'
import {
  browseGallery,
  clickGenerate,
  fillPrompt,
  gotoGallery,
  hold,
  setMode,
  showOutput,
  stageMedia,
  waitForFocusJobResult,
  waitForGalleryJobFocus,
} from '../helpers'

test.describe.configure({ mode: 'serial' })

test('Flow 1 — gallery image then Focus video', async ({ page, tabRecordingPath }) => {
  // Activates Chromium tab capture with Opus audio → test-results/.../capture.mp4
  void tabRecordingPath

  await gotoGallery(page)
  await hold(page, 800)
  await browseGallery(page)

  await setMode(page, 'Image')
  await fillPrompt(page, 'an astronaut floating above a blue planet, earthrise, cinematic lighting')
  await hold(page, 600)
  await clickGenerate(page)

  // Live render — time-lapse this wait in the edit.
  await waitForGalleryJobFocus(page)
  await expect(await stageMedia(page)).toBeVisible()
  await showOutput(page)

  // Focus defaults to Video when the source is an image.
  await expect(page.getByPlaceholder('Describe the motion… (@ to choose a character)')).toBeVisible()
  await setMode(page, 'Video')
  await fillPrompt(page, 'slow orbit around the astronaut, earth rotating behind, gentle camera drift')
  await hold(page, 600)
  await clickGenerate(page)

  await waitForFocusJobResult(page)
  await expect(page.locator('.stage-pane video')).toBeVisible({ timeout: 60_000 })
  await showOutput(page)
})
