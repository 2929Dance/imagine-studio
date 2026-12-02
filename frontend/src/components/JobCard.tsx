import { api, thumbUrl } from '../lib/api'
import { Square } from 'lucide-react'
import type { Capabilities, Job } from '../lib/api'
import { useJobLive } from '../hooks/useJobLive'
import { jobPrompt } from '../lib/presets'
import { MentionText } from './MentionText'
import { useI18n } from '../i18n/I18nProvider'
import { statusLabel } from '../i18n/messages'

export function JobCard({ job, onFinished, frameId, part = 'all', caps }: {
  job: Job; onFinished: () => void; frameId?: string; caps?: Capabilities | null
  /** 'media' = previews only, 'info' = progress and prompts only (for a side panel) */
  part?: 'all' | 'media' | 'info'
}) {
  const { locale, t } = useI18n()
  const live = useJobLive(job, onFinished)
  const n = job.request.variants
  const active = live.status === 'queued' || live.status === 'running'
  const label = statusLabel(locale, live.status === 'running' ? live.stage : live.status)

  if (part === 'info') {
    return (
      <div className={`job job-info ${live.status}`}>
        {live.error && <div className="error">{live.error}</div>}
        <div className="details">
          <div className="field"><b>{t('prompt')}</b><p><MentionText text={jobPrompt(job)} refmods={job.request.h3.refmods} caps={caps} /></p></div>
          {Array.from({ length: n }, (_, i) => live.renders[i]?.prompt ? (
            <div key={i} className="field"><b>{n > 1 ? t('enhancedNumber', { count: i + 1 }) : t('enhanced')}</b><p className="enh">{live.renders[i].prompt}</p></div>
          ) : null)}
        </div>
        {active && (
          <div className="job-foot">
            <div className="job-head"><span className="kind">{t(job.request.kind)}</span><span className="stage">{label}</span></div>
            <div className="bar striped"><div style={{ width: `${Math.round(live.progress * 100)}%` }} /></div>
            <div className="actions">
              <button className="danger" onClick={() => api.cancel(job.id).catch(() => {})}><Square aria-hidden="true" /> {t('cancel')}</button>
            </div>
          </div>
        )}
      </div>
    )
  }

  return (
    <div className={`job ${live.status}`}>
      {part === 'all' && (
        <>
          <div className="job-head">
            <span className="kind">{t(job.request.kind)}</span>
            <span className="job-prompt">{jobPrompt(job)}</span>
            <span className="stage">{label}</span>
            {active && <button className="ghost" onClick={() => api.cancel(job.id).catch(() => {})}>{t('cancel')}</button>}
          </div>
          {active && <div className="bar"><div style={{ width: `${Math.round(live.progress * 100)}%` }} /></div>}
          {live.error && <div className="error">{live.error}</div>}
        </>
      )}
      <div className="job-renders">
        {Array.from({ length: n }, (_, i) => {
          const r = live.renders[i]
          return (
            <div key={i} className="job-render">
              {r?.preview ? (r.preview.mime.startsWith('video') ? (
                <video src={r.preview.src} autoPlay loop muted playsInline />
              ) : (
                <img src={r.preview.src} alt={t('preview')} />
              )) : (frameId ?? job.request.source_asset_id) && (
                <img src={thumbUrl((frameId ?? job.request.source_asset_id)!)} alt={t('firstFrame')} />
              )}
              {r?.preview?.total ? <div className="step">{r.preview.step}/{r.preview.total}</div> : null}
              {part === 'all' && r?.prompt && <p className="enh">{r.prompt}</p>}
            </div>
          )
        })}
      </div>
    </div>
  )
}
