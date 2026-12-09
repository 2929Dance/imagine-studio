import { mkdir } from 'node:fs/promises'
import { dirname } from 'node:path'
import type { Page } from '@playwright/test'

/**
 * Record the tab with Chromium's native CDP encoder (M153+), including Opus audio.
 * Playwright's built-in `recordVideo` uses screencast + ffmpeg `-an` and cannot save sound.
 *
 * @see https://github.com/microsoft/playwright/issues/4870
 * @see https://github.com/paulirish/chrome-capture
 */
export async function startTabRecording(
  page: Page,
  opts: {
    outputPath: string
    audio?: boolean
    maxWidth?: number
    maxHeight?: number
    frameRate?: number
  },
) {
  const session = await page.context().newCDPSession(page)
  const { stream } = await session.send('Page.startScreenRecording', {
    audio: opts.audio ?? true,
    maxWidth: opts.maxWidth ?? 1440,
    maxHeight: opts.maxHeight ?? 900,
    frameRate: opts.frameRate ?? 30,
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
      const { writeFile } = await import('node:fs/promises')
      await writeFile(opts.outputPath, Buffer.concat(chunks))
      return opts.outputPath
    },
  }
}
