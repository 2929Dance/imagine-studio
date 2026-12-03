import type { Job } from './api'

export const RESULT_WAIT_MS = 20000

export function awaitingResult(job: Job, have: Set<string>, settled: Set<string>, now: number): boolean {
  return job.status === 'done' && !settled.has(job.id)
    && now < Date.parse(job.finished_at ?? '') + RESULT_WAIT_MS
    && job.renders.some((render) => render.asset_ids.length > 0)
    && !job.renders.some((render) => render.asset_ids.some((id) => have.has(id)))
}
