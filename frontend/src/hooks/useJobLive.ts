import { useEffect, useState } from 'react'
import type { Job } from '../lib/api'

export interface RenderLive {
  attempt: number
  prompt: string
  preview: { src: string; mime: string; step?: number; total?: number } | null
  skipped: boolean
}
export interface JobLive {
  status: string
  stage: string
  progress: number
  error: string | null
  renders: Record<number, RenderLive>
}

const empty = (job: Job): JobLive => ({
  status: job.status, stage: job.stage, progress: job.progress, error: job.error, renders: {},
})

/** Follows one job over SSE; closes itself once the job reaches a terminal state. */
export function useJobLive(job: Job, onFinished: () => void): JobLive {
  const [live, setLive] = useState<JobLive>(() => empty(job))
  const finished = ['done', 'failed', 'cancelled'].includes(job.status)

  useEffect(() => {
    if (finished) return
    const es = new EventSource(`/api/jobs/${job.id}/events`)
    let cancelled = false
    const patchRender = (i: number, f: (r: RenderLive) => RenderLive) =>
      setLive((l) => ({ ...l, renders: { ...l.renders, [i]: f(l.renders[i] ?? { attempt: -1, prompt: '', preview: null, skipped: false }) } }))
    const on = (name: string, fn: (d: any) => void) =>
      es.addEventListener(name, (e) => fn(JSON.parse((e as MessageEvent).data)))

    on('status', (d) => {
      if (d.status === 'cancelled') cancelled = true
      setLive((l) => ({
        ...l, status: d.status, stage: d.stage, progress: d.progress, error: d.error,
        renders: d.status === 'cancelled'
          ? Object.fromEntries(Object.entries(l.renders).map(([i, r]) => [i, { ...r, preview: null }]))
          : l.renders,
      }))
      if (['done', 'failed', 'cancelled'].includes(d.status)) {
        es.close()
        onFinished()
      }
    })
    on('progress', (d) => setLive((l) => ({ ...l, stage: d.stage, progress: d.pct })))
    on('enhance.delta', (d) =>
      // a retry restarts the text, so a new attempt replaces it
      patchRender(d.render, (r) => ({ ...r, attempt: d.attempt, prompt: d.attempt === r.attempt ? r.prompt + d.text : d.text })))
    on('enhance.done', (d) => patchRender(d.render, (r) => ({ ...r, prompt: d.prompt })))
    // the first preview of each render is just noise, so it is skipped (unless it is the finished clip)
    on('preview', (d) => {
      // a cancelled job may still flush a last frame while ComfyUI winds down
      if (cancelled) return
      patchRender(d.render, (r) => r.skipped || d.final
        ? {
            ...r,
            preview: { src: `data:${d.mime};base64,${d.data}`, mime: d.mime, step: d.step, total: d.total },
          }
        : { ...r, skipped: true })
    })
    return () => es.close()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.id, finished])

  return finished && live.status !== job.status ? empty(job) : live
}
