import { mkdir, writeFile } from 'node:fs/promises'
import { dirname } from 'node:path'
import type { Page } from '@playwright/test'

export type TabRecordingOptions = {
  outputPath: string
  audio?: boolean
  maxWidth?: number
  maxHeight?: number
  frameRate?: number
}

export function captureSize() {
  const width = Number(process.env.INTRO_CAPTURE_WIDTH ?? 1920)
  const height = Number(process.env.INTRO_CAPTURE_HEIGHT ?? 1080)
  const scale = Number(process.env.INTRO_DEVICE_SCALE ?? 1)
  const dsf = Number.isFinite(scale) && scale > 0 ? scale : 1
  const w = Number.isFinite(width) && width > 0 ? width : 1920
  const h = Number.isFinite(height) && height > 0 ? height : 1080
  // CDP max* is the encode ceiling; multiply by DSF so a 2× backing store is not downscaled soft.
  return {
    width: w,
    height: h,
    maxWidth: Math.round(w * dsf),
    maxHeight: Math.round(h * dsf),
    frameRate: Number(process.env.INTRO_CAPTURE_FPS ?? 60) || 60,
  }
}

/**
 * Record the tab with Chromium's native CDP encoder (M153+), including Opus audio.
 * Playwright's built-in `recordVideo` uses screencast + ffmpeg `-an` and cannot save sound.
 *
 * @see https://github.com/microsoft/playwright/issues/4870
 * @see https://github.com/paulirish/chrome-capture
 */
export async function startTabRecording(page: Page, opts: TabRecordingOptions) {
  const defaults = captureSize()
  const session = await page.context().newCDPSession(page)
  const { stream } = await session.send('Page.startScreenRecording', {
    audio: opts.audio ?? true,
    maxWidth: opts.maxWidth ?? defaults.maxWidth,
    maxHeight: opts.maxHeight ?? defaults.maxHeight,
    frameRate: opts.frameRate ?? defaults.frameRate,
  })

  return {
    async stop() {
      await session.send('Page.stopScreenRecording')
      const chunks: Buffer[] = []
      for (;;) {
        const { data, base64Encoded, eof } = await session.send('IO.read', { handle: stream })
        chunks.push(Buffer.from(data, base64Encoded ? 'base64' : 'utf8'))
        if (eof) break
      }
      await session.send('IO.close', { handle: stream }).catch(() => {})
      await session.detach().catch(() => {})
      await mkdir(dirname(opts.outputPath), { recursive: true })
      await writeFile(opts.outputPath, Buffer.concat(chunks))
      return opts.outputPath
    },
  }
}
