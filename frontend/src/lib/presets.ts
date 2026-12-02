import type { Asset, AssetNode, Job } from './api'

// ResolutionSelector computes pixels as megapixels * 1024^2 and snaps to a multiple of 32.
// At 2:3: 0.4 -> 512x768, 0.8 -> 736x1120.
export const VIDEO_RES = [
  { label: '0.4 MP', mp: 0.4 },
  { label: '0.8 MP', mp: 0.8 },
  { label: '1.2 MP', mp: 1.2 },
]
export const IMAGE_RES = [
  { label: '0.5 MP', mp: 0.5 },
  { label: '1 MP', mp: 1 },
  { label: '2 MP', mp: 2 },
]

export const shortAspect = (a: string) => a.split(' ')[0]

/** Tree-row title for a video: its generation size, or what post-processing made it. */
export function videoLabel(p: Record<string, any>): string {
  if (p.upscale > 1) return '🖼️ Upscaled'
  if (p.interpolate > 1) return '🖼️ Interpolated'
  const res = VIDEO_RES.find((r) => Math.abs(r.mp - p.megapixels) < 0.01)?.label ?? `${p.megapixels} MP`
  return `▶️ ${res}${p.duration ? ` ${p.duration}s` : ''}`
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

/** Prompt as the user typed it: refmods are submitted as @mentions but stored separately. */
export function promptWithMentions(prompt: string, refmods?: { name: string }[]): string {
  const tags = (refmods ?? []).map((r) => `@${refmodLabel(r.name)}`).join(' ')
  return tags ? `${tags} ${prompt}` : prompt
}

export const jobPrompt = (j: Job) => j.request.kind === 'video' ? promptWithMentions(j.request.prompt, j.request.video.refmods)
  : j.request.reference_refmod ? promptWithMentions(j.request.prompt, [{ name: j.request.reference_refmod }]) : j.request.prompt

/** A job that just finished but whose result is not in `have` (the loaded assets) yet; it stays visible until it is. */
export const awaitingResult = (j: Job, have: Set<string>) =>
  j.status === 'done' && Date.now() - Date.parse(j.finished_at ?? '') < 20000
  && j.renders.some((r) => r.asset_ids.length > 0) && !j.renders.some((r) => r.asset_ids.some((id) => have.has(id)))

/** Resolve `@name` mentions of known refmods: returns the prompt without them and the matched refmod names. */
export function extractMentions(prompt: string, refmods: string[]): { prompt: string; refmods: string[] } {
  const found: string[] = []
  const text = prompt.replace(/(^|\s)@([\w-]+)/g, (m, lead: string, tag: string) => {
    const hit = refmods.find((n) => refmodLabel(n).toLowerCase() === tag.toLowerCase())
    if (!hit) return m
    if (!found.includes(hit)) found.push(hit)
    return lead
  })
  return { prompt: text.replace(/[ \t]{2,}/g, ' ').trim(), refmods: found }
}
