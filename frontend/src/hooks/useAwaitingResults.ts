import { useEffect, useState } from 'react'
import type { Job } from '../lib/api'
import { awaitingResult, RESULT_WAIT_MS } from '../lib/jobs'
import { useDismissed } from './useDismissed'

export function useAwaitingResults(jobs: Job[], have: Set<string>): Set<string> {
  const [settled, settle] = useDismissed()
  const [now, setNow] = useState(Date.now)
  const waiting = new Set(jobs.filter((job) => awaitingResult(job, have, settled, now)).map((job) => job.id))

  useEffect(() => {
    for (const job of jobs) {
      if (job.status === 'done' && !settled.has(job.id)
        && job.renders.some((render) => render.asset_ids.some((id) => have.has(id)))) {
        settle(job.id)
      }
    }
    const deadlines = jobs.filter((job) => awaitingResult(job, have, settled, now))
      .map((job) => Date.parse(job.finished_at ?? '') + RESULT_WAIT_MS)
    if (!deadlines.length) return
    const timer = setTimeout(() => setNow(Date.now()), Math.max(0, Math.min(...deadlines) - Date.now()))
    return () => clearTimeout(timer)
  }, [jobs, have, settled, settle, now])

  return waiting
}
