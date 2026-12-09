import { expect, type Locator, type Page } from '@playwright/test'

export const jobTimeout = () => Number(process.env.INTRO_JOB_TIMEOUT_MS ?? 30 * 60 * 1000)
/** Partial text typed after `@` to open the mention list (default `@mi`). */
export const refmodPrefix = () => process.env.INTRO_REFMOD_PREFIX ?? 'mi'
/** Label shown in the popover / inserted into the prompt (default `mio`). */
export const refmodLabel = () => process.env.INTRO_REFMOD_LABEL ?? 'mio'

/** Gallery stays mounted with `display:none` under Focus, so prefer the visible bar only. */
export const promptBar = (page: Page) => page.locator('form.promptbar').filter({ visible: true })

export async function gotoGallery(page: Page) {
  await page.goto('/#/')
  await expect(page.locator('.shell')).toBeVisible()
  // Desktop keeps the panel open; expand if a narrow viewport hid it.
  const show = page.getByRole('button', { name: 'Show generation panel' })
  if (await show.isVisible().catch(() => false)) await show.click()
  await expect(promptBar(page)).toBeVisible()
}

/** Scroll the gallery main pane down, pause, then back to the top (intro establishing shot). */
export async function browseGallery(page: Page, opts: { downPx?: number; pauseMs?: number } = {}) {
  const downPx = opts.downPx ?? 900
  const pauseMs = opts.pauseMs ?? 1000
  const main = page.locator('main').filter({ visible: true })
  await expect(main).toBeVisible()
  await main.evaluate((el, y) => el.scrollTo({ top: y, behavior: 'smooth' }), downPx)
  await hold(page, pauseMs)
  await main.evaluate((el) => el.scrollTo({ top: 0, behavior: 'smooth' }))
  await hold(page, pauseMs)
}

export async function setMode(page: Page, mode: 'Image' | 'Video' | 'Edit') {
  await promptBar(page).getByRole('group', { name: 'Mode' }).getByRole('button', { name: mode }).click()
}

export async function fillPrompt(page: Page, text: string) {
  const ta = promptBar(page).locator('textarea')
  await ta.click()
  await ta.fill('')
  await ta.pressSequentially(text, { delay: 25 })
}

/**
 * Type `@` + a short prefix (default `mi`), pause so the mention list is on screen,
 * then click the matching character (default `mio`).
 */
export async function pickMention(
  page: Page,
  opts: { prefix?: string; label?: string; pauseMs?: number } = {},
) {
  const prefix = opts.prefix ?? refmodPrefix()
  const label = opts.label ?? refmodLabel()
  const pauseMs = opts.pauseMs ?? 1200
  const bar = promptBar(page)
  const ta = bar.locator('textarea')
  await ta.click()
  await ta.fill('')
  await ta.pressSequentially(`@${prefix}`, { delay: 80 })
  const option = bar.locator('.popover.mention button').filter({ hasText: new RegExp(`@${label}`, 'i') })
  await expect(option).toBeVisible({ timeout: 10_000 })
  await hold(page, pauseMs)
  await option.click()
}

export async function clickGenerate(page: Page) {
  const go = promptBar(page).locator('button.primary')
  await expect(go).toBeEnabled()
  await go.click()
}

/** Gallery submit navigates `#/j/<id>` then `#/a/<asset>` when the job finishes. */
export async function waitForGalleryJobFocus(page: Page) {
  await page.waitForURL(/#\/j\/[\w-]+/, { timeout: 60_000 })
  await page.waitForURL(/#\/a\/[\w-]+/, { timeout: jobTimeout() })
  await expect(page.locator('.focus')).toBeVisible()
  await expect(page.locator('.stage-pane img, .stage-pane video').first()).toBeVisible({ timeout: 60_000 })
}

/** Focus submit keeps `#/a/<root>?j=<job>` until the result asset is selected. */
export async function waitForFocusJobResult(page: Page) {
  await page.waitForURL(/#\/a\/[\w-]+\?j=[\w-]+/, { timeout: 60_000 })
  await page.waitForURL((url) => /#\/a\/[\w-]+$/.test(url.hash), { timeout: jobTimeout() })
  await expect(page.locator('.stage-pane video, .stage-pane img').first()).toBeVisible({ timeout: 60_000 })
}

/** Wall-clock pause (avoids page.waitForTimeout being a no-op when the page is busy). */
export async function hold(_page: Page, ms: number) {
  await new Promise<void>((resolve) => setTimeout(resolve, ms))
}

/** Hold on the finished result so the capture can linger before the next flow. */
export const outputHoldMs = () => {
  const n = Number(process.env.INTRO_OUTPUT_HOLD_MS ?? 6000)
  return Number.isFinite(n) && n > 0 ? n : 6000
}

export async function showOutput(page: Page, ms = outputHoldMs()) {
  const video = page.locator('.stage-pane video').filter({ visible: true }).first()
  if (await video.count()) {
    // Click first so unmuted play counts as a user gesture.
    await video.click({ force: true })
    await video.evaluate(async (el) => {
      const v = el as HTMLVideoElement
      v.muted = false
      v.volume = 1
      try { await v.play() } catch { /* still linger on the frame if play fails */ }
    })
  }
  // Keep the page "alive" for the recorder: tick once near the end.
  await hold(page, Math.max(0, ms - 200))
  const box = page.viewportSize()
  await page.mouse.move(Math.floor((box?.width ?? 1920) / 2), Math.floor((box?.height ?? 1080) / 2))
  await hold(page, 200)
}

export async function openReel(page: Page) {
  await page.getByRole('button', { name: 'Reel' }).click()
  await page.waitForURL(/#\/reel/)
  await expect(page.locator('.reel')).toBeVisible()
}

export async function scrollReelDown(page: Page, steps = 2) {
  const scroll = page.locator('.reel-scroll')
  await expect(scroll).toBeVisible()
  const items = page.locator('.reel-item')
  await expect(items.first()).toBeVisible({ timeout: 30_000 })
  for (let i = 0; i < steps; i++) {
    await hold(page, 1500)
    await page.keyboard.press('ArrowDown')
    await hold(page, 800)
  }
  await hold(page, 1500)
}

export async function stageMedia(page: Page): Promise<Locator> {
  return page.locator('.stage-pane video, .stage-pane img').first()
}
