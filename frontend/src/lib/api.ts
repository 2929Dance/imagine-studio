export type Kind = 'image' | 'video' | 'edit'
export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

export interface RefmodRef { name: string; strength: number; copies?: number }
export interface ImageParams {
  aspect_ratio: string; megapixels: number; seed: number | null
  model?: 'moss' | 'h3still' | null
  moss_model?: string | null
}
export interface VideoParams extends Omit<ImageParams, 'model'> {
  duration: number; upscale: number; interpolate: number
}
export interface H3Params {
  steps: 6 | 8 | 10; refmods: RefmodRef[]
  model?: string | null; sampler?: string | null; motion_lora?: number
}

export interface JobCreate {
  kind: Kind
  prompt: string
  variants: 1 | 2
  enhance: boolean
  llm_temperature?: number | null
  image: ImageParams
  video: VideoParams
  h3: H3Params
  source_asset_id: string | null
  use_source_context: boolean
  parent_id: string | null
  reuse_enhanced_prompt: string | null
  post_of?: string | null
}

export interface Render { index: number; seed: number; enhanced_prompt: string | null; asset_ids: string[] }
export interface Job {
  id: string
  status: JobStatus
  stage: string
  request: JobCreate
  renders: Render[]
  progress: number
  error: string | null
  created_at: string
  finished_at?: string | null
}

export interface Asset {
  id: string
  kind: Kind
  created_at: string
  job_id: string
  parent_id: string | null
  source_asset_id: string | null
  user_prompt: string
  enhanced_prompt: string
  rating?: -1 | 0 | 1
  tags?: string[]
  params: Record<string, any>
  timings: Record<string, number>
}
export interface AssetNode extends Asset { children: AssetNode[]; activity?: string | null }

/** A selectable model or sampler; one that cannot be used right now says why. */
export interface ModelOption { id: string; label: string; note: string; available: boolean; reason: string | null }

export interface Capabilities {
  llm_ok: boolean
  comfy_ok: boolean
  max_refmods: number
  video_max_megapixels: number
  video_max_duration: number
  aspect_ratios: string[]
  refmods: { name: string; has_thumbnail: boolean; members?: { concept_type: string; description: string }[] }[]
  h3_models: ModelOption[]
  h3_samplers: ModelOption[]
  image_models: ModelOption[]
  moss_models: ModelOption[]
  /** The server's default for each, used when a request does not choose */
  h3_model: string
  h3_sampler: string
  image_model: 'moss' | 'h3still'
  moss_model: string | null
  setup_profile: SetupProfile
  /** True when the rendering computer reported Low VRAM, or the local fallback when it could not be asked. */
  low_vram?: boolean
  motion_loras: ModelOption[]
}

export type SetupProfile = 'sfw' | 'nsfw'
export interface SetupItem {
  id: string
  note: string
  profile: SetupProfile | null
  status: 'present' | 'missing' | 'remote' | 'queued' | 'downloading' | 'error'
  bytes: number
  total: number | null
  error: string | null
  needs_token: boolean
  url: string
}
export interface SetupStatus { profile: SetupProfile; running: boolean; ready: boolean; items: SetupItem[]; downloads_enabled: boolean }
export interface DeleteResult { count: number; liked_ids: string[] }
export interface TagCount { tag: string; count: number }
export interface TagChange { old: string | null; next: string | null }
export interface RenderServers { comfy_url: string; llm_url: string; render_token: string }
export interface RenderServerHealth { comfy_ok: boolean; llm_ok: boolean; info_ok: boolean }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, init)
  if (!r.ok) {
    let msg = r.statusText
    try {
      const body = await r.json()
      msg = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch { /* keep statusText */ }
    throw new Error(msg)
  }
  return r.status === 204 ? (undefined as T) : r.json()
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { 'content-type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
})

export const api = {
  servers: () => req<RenderServers>('/settings/servers'),
  saveServers: (body: RenderServers) => req<RenderServers>('/settings/servers', json('PUT', body)),
  serverHealth: () => req<RenderServerHealth>('/settings/servers/health'),
  setup: (profile?: SetupProfile) => req<SetupStatus>(`/setup${profile ? `?profile=${profile}` : ''}`),
  saveSetupProfile: (profile: SetupProfile) => req<SetupStatus>('/setup/profile', json('PUT', { profile })),
  startSetup: (profile: SetupProfile, civitai_token: string | null) => req<SetupStatus>('/setup/download', json('POST', { profile, civitai_token })),
  cancelSetup: () => req<SetupStatus>('/setup/cancel', json('POST')),
  capabilities: () => req<Capabilities>('/capabilities'),
  createJob: (b: JobCreate) => req<Job>('/jobs', json('POST', b)),
  listJobs: () => req<Job[]>('/jobs?limit=30'),
  cancel: (id: string) => req<Job>(`/jobs/${id}/cancel`, json('POST')),
  gallery: (before?: string) => req<AssetNode[]>(`/gallery?limit=30${before ? `&before=${encodeURIComponent(before)}` : ''}`),
  tree: (rootId: string) => req<AssetNode>(`/gallery/${rootId}`),
  reel: (limit = 20, rating?: number, tag?: string, character?: string, exclude: string[] = [], avoidFirst?: string) =>
    req<Asset[]>('/reel', json('POST', { limit, rating, tag, character, exclude, avoid_first: avoidFirst })),
  rate: (id: string, rating: -1 | 0 | 1) => req<Asset>(`/assets/${id}/rating`, json('PUT', { rating })),
  tags: () => req<TagCount[]>('/tags'),
  addTag: (tag: string) => req<TagCount>('/tags', json('POST', { tag })),
  renameTag: (old: string, newName: string) => req<{ tag: string; count: number }>('/tags/rename', json('POST', { old, new: newName })),
  deleteTag: (tag: string) => req<{ tag: null; count: number }>('/tags/delete', json('POST', { tag })),
  setTags: (id: string, tags: string[]) => req<Asset>(`/assets/${id}/tags`, json('PUT', { tags })),
  autoTag: (id: string) => req<Asset>(`/assets/${id}/autotag`, { method: 'POST' }),
  characters: () => req<{ name: string; count: number }[]>('/characters'),
  flat: (f: { rating: -1 | 0 | 1 | null; kind?: 'image' | 'video'; tag?: string; character?: string; before?: string; since?: string; until?: string }) => {
    const q = new URLSearchParams({ limit: '50' })
    if (f.rating !== null) q.set('rating', String(f.rating))
    if (f.kind) q.set('kind', f.kind)
    if (f.tag) q.set('tag', f.tag)
    if (f.character) q.set('character', f.character)
    if (f.before) q.set('before', f.before)
    if (f.since) q.set('since', f.since)
    if (f.until) q.set('until', f.until)
    return req<Asset[]>(`/assets?${q}`)
  },
  deleteMany: (ids: string[], dryRun = false, confirmedLikedIds: string[] = []) =>
    req<DeleteResult>('/assets/delete', json('POST', { ids, dry_run: dryRun, confirmed_liked_ids: confirmedLikedIds })),
  remix: (id: string, reusePrompt: boolean) => req<JobCreate>(`/assets/${id}/remix?reuse_prompt=${reusePrompt}`, json('POST')),
  postprocess: (id: string, upscale: number, interpolate: number) =>
    req<Job>(`/assets/${id}/postprocess`, json('POST', { upscale, interpolate })),
  deleteAsset: (id: string) => req<void>(`/assets/${id}`, json('DELETE')),
}

export const fileUrl = (id: string) => `/api/assets/${id}/file`
export const downloadUrl = (id: string) => `/api/assets/${id}/download`
export const thumbUrl = (id: string) => `/api/assets/${id}/thumbnail`
export const galleryThumbUrl = (id: string) => `/api/assets/${id}/gallery-thumbnail`
export const refmodThumb = (name: string) => `/api/refmods/${encodeURIComponent(name)}/thumbnail`

export const defaultRequest = (kind: Kind): JobCreate => ({
  kind,
  prompt: '',
  variants: 1,
  enhance: true,
  image: { aspect_ratio: '2:3 (Portrait Photo)', megapixels: 2, seed: null },
  video: { aspect_ratio: '2:3 (Portrait Photo)', megapixels: 0.4, duration: 6, upscale: 1, interpolate: 1, seed: null },
  h3: { steps: 8, refmods: [], motion_lora: 0 },
  source_asset_id: null,
  use_source_context: true,
  parent_id: null,
  reuse_enhanced_prompt: null,
})
