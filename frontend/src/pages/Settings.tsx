import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import type { ModelOption, Preferences, SetupItem, SetupProfile, SetupStatus } from '../lib/api'

const gb = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`)

const label = (i: SetupItem) => {
  if (i.status === 'present') return '✓ Installed'
  if (i.status === 'downloading') return i.total ? `${Math.floor((i.bytes / i.total) * 100)}% · ${gb(i.bytes)} / ${gb(i.total)}` : gb(i.bytes)
  if (i.status === 'queued') return 'Queued'
  if (i.status === 'error') return i.error ?? 'Failed'
  return i.needs_token ? 'Needs Civitai token' : 'Missing'
}

/** One group of mutually exclusive choices. One that cannot be used right now is shown with the reason but cannot be picked. */
function ModelChoice({ title, options, value, onPick }: {
  title: string; options: ModelOption[]; value: string; onPick: (id: string) => void
}) {
  return (
    <fieldset className="model-choice">
      <legend>{title}</legend>
      {options.map((o) => (
        <label key={o.id} className={`${o.id === value ? 'on' : ''}${o.available ? '' : ' missing'}`}>
          <input type="radio" name={title} checked={o.id === value} disabled={!o.available && o.id !== value} onChange={() => onPick(o.id)} />
          <span>
            <b>{o.label}</b>
            <small className="hint">{o.note}</small>
            {!o.available && <small className="error">Not available: {o.reason}</small>}
          </span>
        </label>
      ))}
    </fieldset>
  )
}

function GenerationModels() {
  const [prefs, setPrefs] = useState<Preferences | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { api.preferences().then(setPrefs).catch((e) => setError((e as Error).message)) }, [])
  const pick = (patch: { h3_model?: string; h3_sampler?: string; edit_model?: string }) => {
    setError(null)
    api.setPreferences(patch).then(setPrefs).catch((e) => setError((e as Error).message))
  }
  return (
    <section>
      <h3>Generation models</h3>
      <p className="hint">The choice applies to the next generation. A running one finishes with the model it started with.</p>
      {prefs && (<>
        <ModelChoice title="Video" options={prefs.h3_models} value={prefs.h3_model} onPick={(h3_model) => pick({ h3_model })} />
        <ModelChoice title="Video sampler" options={prefs.h3_samplers} value={prefs.h3_sampler} onPick={(h3_sampler) => pick({ h3_sampler })} />
        <ModelChoice title="Image edits" options={prefs.edit_models} value={prefs.edit_model} onPick={(edit_model) => pick({ edit_model })} />
      </>)}
      {error && <p className="error">{error}</p>}
    </section>
  )
}

export function Settings({ onClose }: { onClose: () => void }) {
  return (
    <main className="setup settings">
      <div className="settings-head">
        <h2>Settings</h2>
        <button className="ghost" onClick={onClose}>← Back</button>
      </div>
      <GenerationModels />
      <ModelFiles onDone={onClose} />
    </main>
  )
}

function ModelFiles({ onDone }: { onDone: () => void }) {
  const [st, setSt] = useState<SetupStatus | null>(null)
  const [profile, setProfile] = useState<SetupProfile | null>(null)
  const [token, setToken] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [restart, setRestart] = useState(false)
  const wasRunning = useRef(false)
  const presentAtStart = useRef(0)
  const present = st?.items.filter((i) => i.status === 'present').length ?? 0
  // undefined = untouched: the first item starts expanded to show that rows can be opened
  const [openId, setOpen] = useState<string | null | undefined>(undefined)
  const open = openId === undefined ? st?.items[0]?.id ?? null : openId

  const refresh = useCallback((p?: SetupProfile) => api.setup(p).then((s) => { setSt(s); return s }).catch((e) => { setError((e as Error).message); return null }), [])

  useEffect(() => { refresh().then((s) => s && setProfile((p) => p ?? s.profile)) }, [refresh])
  useEffect(() => {
    if (!st?.running) return
    const t = setInterval(() => refresh(), 1000)
    return () => clearInterval(t)
  }, [st?.running, refresh])

  const pick = (p: SetupProfile) => { setProfile(p); refresh(p) }
  useEffect(() => {
    const running = !!st?.running
    if (wasRunning.current && !running && present > presentAtStart.current) setRestart(true)
    wasRunning.current = running
  }, [st?.running, present])
  const start = () => {
    setError(null)
    presentAtStart.current = present
    setRestart(false)
    api.startSetup(profile ?? 'sfw', token.trim() || null).then(setSt).catch((e) => setError((e as Error).message))
  }
  const cancel = () => api.cancelSetup().then(setSt).catch((e) => setError((e as Error).message))

  const missing = st?.items.filter((i) => i.status !== 'present') ?? []
  const needsToken = missing.some((i) => i.needs_token)
  const failed = missing.some((i) => i.status === 'error')

  return (
    <section className="settings-files">
      <h3>Model files</h3>
      <p className="hint">Downloads go to <code>backend/models</code>. Files you already have are kept and interrupted downloads resume.</p>
      <div className="setup-profile">
        {(['sfw', 'nsfw'] as const).map((p) => (
          <button key={p} className={profile === p ? 'on' : ''} disabled={st?.running} onClick={() => pick(p)}>{p.toUpperCase()}</button>
        ))}
        <span className="hint">{profile === 'nsfw' ? 'Moody Moss Mix and the unlocked H3 LoRAs' : 'The stock Moss Image model'}</span>
      </div>
      {needsToken && (
        <label className="setup-token">
          <span className="hint">Civitai API token (kept in memory only; or download those files yourself)</span>
          <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Civitai API token" autoComplete="off" />
        </label>
      )}
      <ul className="setup-items">
        {st?.items.map((i) => (
          <li key={i.id} className={`${i.status}${open === i.id ? ' open' : ''}`}>
            <div className="setup-row" role="button" tabIndex={0} title="Show where to get this file manually"
              onClick={() => setOpen(open === i.id ? null : i.id)}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpen(open === i.id ? null : i.id) } }}>
              <span className="setup-name" title={i.id}>{i.note || i.id}</span>
              <span className={i.status === 'error' || i.needs_token ? 'error' : 'hint'}>{label(i)}</span>
            </div>
            {open === i.id && (
              <dl className="setup-detail">
                <dt>File name</dt><dd><code>{i.id.split('/').pop()}</code></dd>
                <dt>Folder</dt><dd><code>backend/models/{i.id.includes('/') ? i.id.slice(0, i.id.lastIndexOf('/')) : ''}</code></dd>
                <dt>URL</dt><dd><a href={i.url} target="_blank" rel="noreferrer">{i.url}</a></dd>
              </dl>
            )}
            {i.status === 'downloading' && <progress value={i.total ? i.bytes / i.total : undefined} max={1} />}
          </li>
        ))}
      </ul>
      {error && <p className="error">{error}</p>}
      {restart && !st?.running && (
        <p className="setup-restart"><b>Restart required.</b> Stop and start Imagine Studio again so the new models are loaded.</p>
      )}
      <div className="setup-actions">
        {st?.running
          ? <button onClick={cancel}>Cancel</button>
          : st?.ready
            ? <button className="primary" onClick={onDone}>Done</button>
            : <>
                <button className="primary" disabled={!st || !missing.length} onClick={start}>{failed ? 'Retry' : 'Download'} {missing.length} file{missing.length === 1 ? '' : 's'}</button>
                <button className="ghost" onClick={onDone}>Skip for now</button>
              </>}
      </div>
    </section>
  )
}
