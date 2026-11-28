import { useJobLive } from '../hooks/useJobLive'
import type { Job } from '../lib/api'

/** The latest streamed preview of a running job, filling its (positioned) parent. Mount it only while the job runs. */
export function LivePreview({ job }: { job: Job }) {
  const live = useJobLive(job, () => {})
  const p = Object.values(live.renders).map((r) => r.preview).filter((x) => x !== null).pop()
  if (!p) return null
  return p.mime.startsWith('video')
    ? <video className="live-preview" src={p.src} autoPlay loop muted playsInline />
    : <img className="live-preview" src={p.src} alt="" />
}
