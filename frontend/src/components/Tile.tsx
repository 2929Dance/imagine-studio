import { useState } from 'react'
import { fileUrl, thumbUrl } from '../lib/api'
import type { AssetNode, Job } from '../lib/api'
import { countDescendants, newest, pendingFor } from '../lib/presets'

/** Gallery card for an asset and, when stacked, a count of what was derived from it. */
export function Tile({ a, onOpen, selecting, picked, onToggle, previewAll, jobs }: {
  a: AssetNode; onOpen: (a: AssetNode) => void; selecting: boolean; picked: boolean; onToggle: (a: AssetNode) => void; previewAll: boolean; jobs: Job[]
}) {
  const [hover, setHover] = useState(false)
  const n = countDescendants(a)
  const last = newest(a)
  const live = hover || previewAll
  const { queued, running } = pendingFor(a, jobs)
  const pending = queued + running
  return (
    <button className={`tile ${picked ? 'picked' : ''} ${selecting ? 'selecting' : ''} ${pending ? 'pending' : ''}`} onClick={() => (selecting ? onToggle(a) : onOpen(last))} title={a.user_prompt}
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      <img src={thumbUrl(a.id)} alt={a.user_prompt} loading="lazy" />
      {live && (last.kind === 'video'
        ? <video className="hover-preview" src={fileUrl(last.id)} poster={thumbUrl(last.id)} muted loop autoPlay playsInline />
        : last.id !== a.id && <img className="hover-preview" src={thumbUrl(last.id)} alt="" />)}
      {a.kind === 'video' && <span className="badge play">▶</span>}
      {a.rating ? <span className="badge rate">{a.rating > 0 ? '👍' : '👎'}</span> : null}
      {selecting && <span className="check">{picked ? '✔' : ''}</span>}
      {n > 0 && <span className="badge count">+{n}</span>}
      {pending > 0 && (
        <span className={`badge pending ${running ? 'running' : ''}`} title={`${running ? `${running} running` : ''}${running && queued ? ', ' : ''}${queued ? `${queued} queued` : ''}`}>
          {running ? 'Running' : 'Queued'}{pending > 1 ? ` ×${pending}` : ''}
        </span>
      )}
    </button>
  )
}
