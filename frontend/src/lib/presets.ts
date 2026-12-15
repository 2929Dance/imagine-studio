import type { Asset, AssetNode, Job } from './api'
import { formatMessage } from '../i18n/messages'
import type { Locale, MessageKey } from '../i18n/messages'

// H3 video dimensions snap to 128-pixel boundaries so they align with Sol VAE attention windows.
// At 2:3: 0.4 -> 512x768, 0.8 -> 768x1152.
export const VIDEO_RES = [
  { label: '0.4 MP', mp: 0.4 },
  { label: '0.8 MP', mp: 0.8 },
  { label: '1.2 MP', mp: 1.2 },
]
export const IMAGE_RES = [
  { label: '0.5 MP', mp: 0.5 },
  { label: '1 MP', mp: 1 },
  { label: '2 MP', mp: 2 },
  { label: '4 MP', mp: 4 },
  { label: '8 MP', mp: 8 },
]

export const shortAspect = (a: string) => a.split(' ')[0]

const aspectNames: Record<string, MessageKey> = {
  '1:1 (Square)': 'aspectSquare', '2:3 (Portrait Photo)': 'aspectPortraitPhoto', '3:2 (Photo)': 'aspectPhoto',
  '3:4 (Portrait Standard)': 'aspectPortraitStandard', '4:3 (Standard)': 'aspectStandard',
  '9:16 (Portrait Widescreen)': 'aspectPortraitWidescreen', '16:9 (Widescreen)': 'aspectWidescreen',
  '21:9 (Ultrawide)': 'aspectUltrawide',
}

export function aspectLabel(aspect: string, locale: Locale): string {
  const name = aspectNames[aspect]
  return name ? formatMessage(locale, 'aspectWithName', { ratio: shortAspect(aspect), name: formatMessage(locale, name) }) : aspect
}

/** Tree-row title for a video: its generation size, or what post-processing made it. */
export function videoLabel(p: Record<string, any>, locale: Locale): string {
  if (p.upscale > 1) return formatMessage(locale, 'upscaled')
  if (p.interpolate > 1) return formatMessage(locale, 'interpolated')
  const mp = VIDEO_RES.find((r) => Math.abs(r.mp - p.megapixels) < 0.01)?.mp ?? p.megapixels
  const res = `${typeof mp === 'number' ? new Intl.NumberFormat(locale).format(mp) : mp} MP`
  return `${res}${p.duration ? ` ${formatMessage(locale, 'secondsShort', { count: p.duration })}` : ''}`
}

export function dimensions(aspect: string, mp: number, multiple = 32): string {
  const [w, h] = shortAspect(aspect).split(':').map(Number)
  const scale = Math.sqrt((mp * 1024 * 1024) / (w * h))
  return `${Math.round((w * scale) / multiple) * multiple}×${Math.round((h * scale) / multiple) * multiple}`
}

export interface Row { node: AssetNode; depth: number }

export function flattenTree(root: AssetNode): Row[] {
  const out: Row[] = []
  const walk = (n: AssetNode, depth: number) => {
    out.push({ node: n, depth })
    n.children.forEach((c) => walk(c, depth + 1))
  }
  walk(root, 0)
  return out
}

/** The asset a new video starts from: the selected one (a video contributes its first frame), or the root. */
export function sourceFor(root: AssetNode, selectedId: string | null): Asset | null {
  const find = (n: AssetNode): AssetNode | null =>
    n.id === selectedId ? n : n.children.reduce<AssetNode | null>((f, c) => f ?? find(c), null)
  return selectedId ? find(root) : root
}

/** The asset whose picture is the first frame for a video started from `selectedId`: the nearest image at or above it, else the topmost video. */
export function frameFor(root: AssetNode, selectedId: string | null): Asset | null {
  const path: AssetNode[] = []
  const walk = (n: AssetNode): boolean => {
    path.push(n)
    if (n.id === selectedId || n.children.some(walk)) return true
    path.pop()
    return false
  }
  if (!selectedId) return root
  if (!walk(root)) return null
  return [...path].reverse().find((n) => n.kind === 'image') ?? path[0]
}

/**
 * Aspect ratio to seed the video (and image) prompt from a frame.
 * Edits keep the source picture's shape but may have stored a stale request aspect — walk past them.
 */
export function aspectFromFrame(frame: Asset | null, lookup: (id: string) => Asset | null): string | undefined {
  let cur: Asset | null = frame
  const seen = new Set<string>()
  while (cur && !seen.has(cur.id)) {
    seen.add(cur.id)
    if (cur.params?.op === 'edit' && cur.source_asset_id) {
      cur = lookup(cur.source_asset_id)
      continue
    }
    return typeof cur.params?.aspect_ratio === 'string' ? cur.params.aspect_ratio : undefined
  }
  return undefined
}

export function countDescendants(n: AssetNode): number {
  return n.children.reduce((s, c) => s + 1 + countDescendants(c), 0)
}

/** Unfinished jobs that derive from this asset or anything stacked under it; `progress` is the furthest running one's. */
export function pendingFor(n: AssetNode, jobs: Job[], pct: Record<string, number> = {}): { queued: number; running: number; progress: number; current: Job | null } {
  const ids = new Set<string>()
  const walk = (x: AssetNode) => { ids.add(x.id); x.children.forEach(walk) }
  walk(n)
  const mine = jobs.filter((j) => (j.status === 'queued' || j.status === 'running') && ids.has(j.request.post_of ?? j.request.source_asset_id ?? ''))
  const running = mine.filter((j) => j.status === 'running')
  return {
    queued: mine.length - running.length, running: running.length,
    progress: Math.max(0, ...running.map((j) => pct[j.id] ?? j.progress)),
    current: running[0] ?? null,
  }
}

/** Time of the most recent generation in a stack, derived items included. */
export const latest = (n: AssetNode): number => Math.max(Date.parse(n.created_at), ...n.children.map(latest))
export const newest = (n: AssetNode): AssetNode =>
  n.children.map(newest).reduce((best, c) => (Date.parse(c.created_at) > Date.parse(best.created_at) ? c : best), n)

export const refmodLabel = (name: string) => name.replace(/_?refmod$/i, '')

/** Pure pose_motion RefMods belong in the Motion menu; everything else stays under Character. */
export function isMotionRefmod(ref: { members?: { concept_type: string }[] } | null | undefined): boolean {
  const members = ref?.members ?? []
  return members.length > 0 && members.every((m) => m.concept_type === 'pose_motion')
}

/** Preserve typed mentions; show selected characters for prompts without mentions. */
export function promptWithMentions(prompt: string, refmods?: { name: string }[]): string {
  if (extractMentions(prompt, (refmods ?? []).map((r) => r.name)).refmods.length) return prompt
  const tags = (refmods ?? []).map((r) => `@${refmodLabel(r.name)}`).join(' ')
  return tags ? `${tags} ${prompt}` : prompt
}

export const jobPrompt = (j: Job) => promptWithMentions(j.request.prompt, j.request.h3.refmods)

/** Positions and names of recognized character mentions, in prompt order. */
export function refmodMentions(prompt: string, refmods: string[]): { start: number; end: number; name: string }[] {
  const found: { start: number; end: number; name: string }[] = []
  for (const match of prompt.matchAll(/(^|\s)@([\w-]+)/g)) {
    const name = refmods.find((n) => refmodLabel(n).toLowerCase() === match[2].toLowerCase())
    if (name) {
      const start = match.index + match[1].length
      found.push({ start, end: start + match[2].length + 1, name })
    }
  }
  return found
}

/** Resolve `@name` mentions of known refmods: returns the prompt without them and the matched refmod names. */
export function extractMentions(prompt: string, refmods: string[]): { prompt: string; refmods: string[] } {
  const matches = refmodMentions(prompt, refmods)
  let text = '', end = 0
  for (const match of matches) {
    text += prompt.slice(end, match.start)
    end = match.end
  }
  text += prompt.slice(end)
  return { prompt: text.replace(/[ \t]{2,}/g, ' ').trim(), refmods: [...new Set(matches.map((m) => m.name))] }
}
