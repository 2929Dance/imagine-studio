import { expect, test } from '../fixtures'
import { gotoGallery, hold, openReel, scrollReelDown, showOutput } from '../helpers'

test.describe.configure({ mode: 'serial' })

test('Flow 3 — Reel vertical scroll', async ({ page, tabRecordingPath }) => {
  void tabRecordingPath

  await gotoGallery(page)
  await hold(page, 500)

  await openReel(page)
  await expect(page.locator('.reel-scroll .reel-item').first()).toBeVisible({ timeout: 30_000 })
  await hold(page, 1500)

  await scrollReelDown(page, 3)
  await showOutput(page)
  await page.keyboard.press('Escape')
  await page.waitForURL(/#\/?$/)
})
