import { expect, test } from '@playwright/test'
import {
  clickGenerate,
  gotoGallery,
  hold,
  pickMention,
  setMode,
  stageMedia,
  waitForGalleryJobFocus,
} from '../helpers'

test.describe.configure({ mode: 'serial' })

test('Flow 2 — gallery T2VA with @ character mention', async ({ page }) => {
  await gotoGallery(page)
  await hold(page, 600)

  await setMode(page, 'Video')
  await pickMention(page)
  // Continue the prompt after the inserted `@Label `.
  await page.locator('form.promptbar textarea').pressSequentially(
    'walks through a field of sunflowers in summer, smiling at the camera',
    { delay: 25 },
  )
  await hold(page, 800)
  await clickGenerate(page)

  await waitForGalleryJobFocus(page)
  await expect(await stageMedia(page)).toBeVisible()
  await expect(page.locator('.stage-pane video')).toBeVisible({ timeout: 60_000 })
  await hold(page, 3000)
})
