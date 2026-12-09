# Imagine Studio intro demo (Playwright)

Records three UI flows against a running Studio for a short intro video. Generation is **live** — leave the waits in the capture and time-lapse them in the edit.

## Audio

Playwright’s built-in `recordVideo` **cannot** save sound ([upstream wontfix](https://github.com/microsoft/playwright/issues/4870); ffmpeg is invoked with `-an`).

These flows instead use Chromium’s CDP `Page.startScreenRecording` with `audio: true`, which writes an **AV1 + Opus** `capture.mp4` under `test-results/` (needs **Chrome/Chromium M153+**). Launch also drops Playwright’s default `--mute-audio`.

If recording fails with an unknown CDP method, install current Google Chrome and run:

```bash
INTRO_BROWSER_CHANNEL=chrome npm run test:headed
```

## Prerequisites

1. Local web UI on `http://127.0.0.1:5173` (and a working renderer / Comfy).
2. Chrome/Chromium **M153+** for tab audio in the MP4.
3. At least one RefMod installed (default mention: `@mi` → click `mio`).
4. A few videos already in the gallery so Flow 3 (Reel) has clips to scroll (run earlier flows first, or seed with `backend/tools/demo.py`).

## Setup

```bash
cd scripts/intro-demo
npm install
npm run install:browsers
```

## Run

Studio must already be up on `:5173`.

```bash
# Headless capture (videos under test-results/)
npm test

# Watch the browser while it drives the UI
npm run test:headed

# One flow
npx playwright test flows/01-basic-image-to-video.spec.ts --headed
```

Recordings: `test-results/**/capture.mp4` (video **with tab audio**). HTML report in `playwright-report/`.

## Environment

| Variable | Default | Meaning |
| --- | --- | --- |
| `INTRO_BASE_URL` | `http://127.0.0.1:5173` | Studio origin |
| `INTRO_JOB_TIMEOUT_MS` | `1800000` (30 min) | Max wait per Generate |
| `INTRO_REFMOD_PREFIX` | `mi` | Partial text after `@` before picking (shows the mention list) |
| `INTRO_REFMOD_LABEL` | `mio` | Character label to click in the popover |
| `INTRO_OUTPUT_HOLD_MS` | `6000` | Pause after each flow’s result before moving on |
| `INTRO_BROWSER_CHANNEL` | _(bundled Chromium)_ | Set to `chrome` to use installed Google Chrome (M153+) |
| `INTRO_CAPTURE_WIDTH` | `1920` | Viewport / capture width (CSS px) |
| `INTRO_CAPTURE_HEIGHT` | `1080` | Viewport / capture height (CSS px) |
| `INTRO_CAPTURE_FPS` | `60` | Tab recording frame rate |
| `INTRO_DEVICE_SCALE` | `1` | Device pixel ratio; use `2` for sharper UI (encode ceiling scales with it) |

Capture defaults to **1920×1080 @ 60fps**. Earlier builds inherited Playwright’s `Desktop Chrome` **1280×720** viewport, which made the CDP MP4 look softer than the old `recordVideo` upscale.

Example:

```bash
INTRO_REFMOD_PREFIX=ru INTRO_REFMOD_LABEL=runa INTRO_JOB_TIMEOUT_MS=3600000 npm run test:headed
```

## Flows

1. **Basic** — Gallery **Image** → Generate → Focus **Video** motion → Generate.
2. **RefMod** — Gallery **Video**, `@` mention a character, T2VA Generate.
3. **Reel** — Header **Reel**, scroll down a few snaps, Escape.

See also the flow draft in the agent store (`playwright-intro-video-flows.md`) if you are iterating on beats.
