import { useState } from 'react'
import { Check, Play, ThumbsDown, ThumbsUp } from 'lucide-react'
import { fileUrl, galleryThumbUrl } from '../lib/api'
import type { AssetNode, Job } from '../lib/api'
import { countDescendants, newest, pendingFor } from '../lib/presets'
import { LivePreview } from './LivePreview'
import { useI18n } from '../i18n/I18nProvider'
import { statusLabel } from '../i18n/messages'

const ratio = (j: Job) => {
  const m = /^(\d+):(\d+)/.exec((j.request.kind === 'video' ? j.request.video : j.request.image).aspect_ratio)
  return m ? `${m[1]} / ${m[2]}` : '2 / 3'
}

/** Stand-in for a new root (a job with no source) until its first result exists. */
export function PlaceholderTile({ job, pct, onOpen }: { job: Job; pct: number; onOpen: (j: Job) => void }) {
  const { locale, t } = useI18n()
  const running = job.status === 'running'
  const done = job.status === 'done'
  return (
    <button className={`tile placeholder ${running || done ? 'running' : ''}`} style={{ aspectRatio: ratio(job) }} onClick={() => onOpen(job)}
      title={job.request.prompt}>
      {running && <LivePreview job={job} />}
      <span className="ph-kind">{t(job.request.kind)}</span>
      <span className="ph-prompt">{job.request.prompt || t('noPrompt')}</span>
      <span className="ph-state">{done ? t('finishing') : running ? `${statusLabel(locale, job.stage)} ${new Intl.NumberFormat(locale, { style: 'percent' }).format(pct)}` : t('queued')}</span>
      {(running || done) && <span className="ph-bar"><span style={{ width: `${done ? 100 : Math.round(pct * 100)}%` }} /></span>}
    </button>
  )
}

/** Gallery card for an asset and, when stacked, a count of what was derived from it. */
export function Tile({ a, onOpen, onOpenJob, selecting, picked, onToggle, previewAll, jobs, pct }: {
  a: AssetNode; onOpen: (a: AssetNode) => void; onOpenJob: (j: Job) => void; selecting: boolean; picked: boolean; onToggle: (a: AssetNode) => void; previewAll: boolean; jobs: Job[]
  pct: Record<string, number>
}) {
  const { locale, t } = useI18n()
  const [hover, setHover] = useState(false)
  const n = countDescendants(a)
  const last = newest(a)
  const live = hover || previewAll
  const { queued, running, progress, current } = pendingFor(a, jobs, pct)
  const pending = queued + running
  // a stack that is being generated opens on that generation
  const open = () => (selecting ? onToggle(a) : current ? onOpenJob(current) : onOpen(last))
  return (
    <button className={`tile ${picked ? 'picked' : ''} ${selecting ? 'selecting' : ''} ${pending ? 'pending' : ''}`} onClick={open} title={a.user_prompt}
      aria-pressed={selecting ? picked : undefined}
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      <img src={galleryThumbUrl(a.id)} alt={a.user_prompt} loading="lazy" />
      {current && <LivePreview job={current} />}
      {live && !current && (last.kind === 'video'
        ? <video className="hover-preview" src={fileUrl(last.id)} poster={galleryThumbUrl(last.id)} muted loop autoPlay playsInline />
        : last.id !== a.id && <img className="hover-preview" src={galleryThumbUrl(last.id)} alt="" />)}
      {a.kind === 'video' && <span className="badge play"><Play aria-label={t('video')} /></span>}
      {a.rating ? <span className="badge rate">{a.rating > 0 ? <ThumbsUp aria-label={t('liked')} /> : <ThumbsDown aria-label={t('disliked')} />}</span> : null}
      {selecting && <span className="check" aria-hidden="true">{picked && <Check />}</span>}
      {n > 0 && <span className="badge count">+{new Intl.NumberFormat(locale).format(n)}</span>}
      {pending > 0 && (
        <span className={`badge pending ${running ? 'running' : ''}`} title={[running ? t('pendingRunning', { count: running }) : '', queued ? t('pendingQueued', { count: queued }) : ''].filter(Boolean).join(', ')}>
          {t(running ? 'running' : 'queued')}{pending > 1 ? ` ×${new Intl.NumberFormat(locale).format(pending)}` : ''}
        </span>
      )}
      {running > 0 && <span className="ph-bar"><span style={{ width: `${Math.round(progress * 100)}%` }} /></span>}
    </button>
  )
}
