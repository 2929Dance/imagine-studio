import { expect, test } from '../fixtures'
import {
  clickGenerate,
  gotoGallery,
  hold,
  pickMention,
  promptBar,
  setMode,
  showOutput,
  stageMedia,
  waitForGalleryJobFocus,
} from '../helpers'

test.describe.configure({ mode: 'serial' })

test('Flow 2 — gallery T2VA with @ character mention', async ({ page, tabRecordingPath }) => {
  void tabRecordingPath

  await gotoGallery(page)
  await hold(page, 600)

  await setMode(page, 'Video')
  // Type `@mi`, pause on the mention list, click Mio.
  await pickMention(page)
  // Continue the prompt after the inserted `@mio `.
  await promptBar(page).locator('textarea').pressSequentially(
    'close-up portrait, face filling the frame, wearing a white summer dress, walks through sunflowers in summer, smiling at the camera',
    { delay: 25 },
  )
  await hold(page, 800)
  await clickGenerate(page)

  await waitForGalleryJobFocus(page)
  await expect(await stageMedia(page)).toBeVisible()
  await expect(page.locator('.stage-pane video')).toBeVisible({ timeout: 60_000 })
  await showOutput(page)
})
