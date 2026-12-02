import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import { api } from '../lib/api'
import type { SetupItem, SetupProfile, SetupStatus, TagChange, TagCount } from '../lib/api'
import { ConfirmModal } from '../components/ConfirmModal'

const gb = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`)

const label = (i: SetupItem) => {
  if (i.status === 'present') return 'Installed'
  if (i.status === 'downloading') return i.total ? `${Math.floor((i.bytes / i.total) * 100)}% · ${gb(i.bytes)} / ${gb(i.total)}` : gb(i.bytes)
  if (i.status === 'queued') return 'Queued'
  if (i.status === 'error') return i.error ?? 'Failed'
  return i.needs_token ? 'Needs Civitai token' : 'Missing'
}

const tabs = [{ id: 'models', label: 'Model files' }, { id: 'tags', label: 'Tags' }] as const

export function Settings({ onClose, onTagsChanged }: { onClose: () => void; onTagsChanged: (change: TagChange) => void }) {
  const [tab, setTab] = useState<(typeof tabs)[number]['id']>('models')
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])

  return (
    <main className="setup settings">
      <div className="settings-head">
        <h2>Settings</h2>
        <button className="ghost" onClick={onClose}><ArrowLeft aria-hidden="true" /> Back</button>
      </div>
      <div className="seg settings-tabs" role="tablist" aria-label="Settings sections">
        {tabs.map((item, index) => (
          <button key={item.id} ref={(el) => { tabRefs.current[index] = el }} type="button" role="tab"
            id={`settings-tab-${item.id}`} aria-controls={`settings-panel-${item.id}`}
            aria-selected={tab === item.id} tabIndex={tab === item.id ? 0 : -1}
            className={tab === item.id ? 'on' : ''} onClick={() => setTab(item.id)}
            onKeyDown={(e) => {
              const next = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1
                : e.key === 'ArrowRight' ? (index + 1) % tabs.length
                  : e.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length : null
              if (next === null) return
              e.preventDefault()
              setTab(tabs[next].id)
              tabRefs.current[next]?.focus()
            }}>{item.label}</button>
        ))}
      </div>
      <div role="tabpanel" id="settings-panel-models" aria-labelledby="settings-tab-models" hidden={tab !== 'models'} tabIndex={0}>
        <ModelFiles onDone={onClose} />
      </div>
      <div role="tabpanel" id="settings-panel-tags" aria-labelledby="settings-tab-tags" hidden={tab !== 'tags'} tabIndex={0}>
        <TagManager onChanged={onTagsChanged} />
      </div>
    </main>
  )
}

function TagManager({ onChanged }: { onChanged: (change: TagChange) => void }) {
  const [tags, setTags] = useState<TagCount[] | null>(null)
  const [newTag, setNewTag] = useState('')
  const [search, setSearch] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [confirm, setConfirm] = useState<{ old: TagCount; next: string | null } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const current = await api.tags()
      setTags(current)
      return current
    } catch (e) {
      setError((e as Error).message)
      return null
    }
  }, [])
  useEffect(() => {
    api.tags().then(setTags).catch((e) => setError((e as Error).message))
  }, [])

  const normalized = (s: string) => s.trim().toLowerCase().replace(/\s+/g, ' ').slice(0, 32)
  const add = async () => {
    if (!normalized(newTag)) return
    setBusy(true)
    setError(null)
    try {
      await api.addTag(newTag)
      setNewTag('')
      onChanged({ old: null, next: null })
    } catch (e) {
      setError((e as Error).message)
    } finally {
      await refresh()
      setBusy(false)
    }
  }
  const change = async (item: { old: TagCount; next: string | null }) => {
    setConfirm(null)
    setBusy(true)
    setError(null)
    let result: string | null = null
    let succeeded = false
    try {
      result = item.next === null
        ? (await api.deleteTag(item.old.tag)).tag
        : (await api.renameTag(item.old.tag, item.next)).tag
      succeeded = true
      setEditing(null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      const current = await refresh()
      if (succeeded) onChanged({ old: item.old.tag, next: result })
      else if (current && !current.some((t) => t.tag === item.old.tag)) {
        const next = item.next === null ? null : normalized(item.next)
        onChanged({ old: item.old.tag, next: next && current.some((t) => t.tag === next) ? next : null })
        setEditing(null)
      }
      setBusy(false)
    }
  }

  const visible = tags?.filter((t) => t.tag.includes(search.trim().toLowerCase())) ?? []
  const target = confirm?.next == null ? null : normalized(confirm.next)
  const targetExists = target !== null && tags?.some((t) => t.tag === target)
  return (
    <section className="settings-tags">
      <h3>Tags</h3>
      <p className="hint">Manage the vocabulary used for filters and automatic tagging. Renaming or deleting a tag changes every asset using it.</p>
      <form className="tag-manage-form" onSubmit={(e) => { e.preventDefault(); void add() }}>
        <input aria-label="New tag" placeholder="New tag" maxLength={32} value={newTag} onChange={(e) => setNewTag(e.target.value)} disabled={busy} />
        <button type="submit" disabled={busy || !normalized(newTag)}>Add tag</button>
      </form>
      <input className="tag-manage-search" aria-label="Search tags" placeholder="Search tags" value={search} onChange={(e) => setSearch(e.target.value)} />
      {error && <p className="error" role="alert">{error}</p>}
      {tags === null ? <p className="hint">{error ? 'Could not load tags.' : 'Loading tags…'}</p>
        : visible.length === 0 ? <p className="hint">{tags.length ? 'No matching tags.' : 'No tags yet.'}</p>
          : <ul className="tag-manage-list">
              {visible.map((t) => (
                <li key={t.tag}>
                  {editing === t.tag ? (
                    <form className="tag-manage-form" onSubmit={(e) => {
                      e.preventDefault()
                      if (normalized(name) && normalized(name) !== t.tag) setConfirm({ old: t, next: name })
                    }}>
                      <input aria-label={`Rename ${t.tag}`} maxLength={32} value={name} onChange={(e) => setName(e.target.value)} disabled={busy} autoFocus />
                      <button type="submit" disabled={busy || !normalized(name) || normalized(name) === t.tag}>Save</button>
                      <button type="button" disabled={busy} onClick={() => setEditing(null)}>Cancel</button>
                    </form>
                  ) : (
                    <>
                      <span className="tag-manage-name">{t.tag}</span>
                      <span className="hint">{t.count} asset{t.count === 1 ? '' : 's'}</span>
                      <button disabled={busy} onClick={() => { setEditing(t.tag); setName(t.tag) }} aria-label={`Rename ${t.tag}`}>Rename</button>
                      <button className="danger" disabled={busy} onClick={() => setConfirm({ old: t, next: null })} aria-label={`Delete ${t.tag}`}>Delete</button>
                    </>
                  )}
                </li>
              ))}
            </ul>}
      {confirm && (
        <ConfirmModal title={confirm.next === null ? `Delete "${confirm.old.tag}"?` : `Rename "${confirm.old.tag}"?`}
          confirmLabel={confirm.next === null ? 'Delete tag' : targetExists ? 'Merge tags' : 'Rename tag'}
          danger={confirm.next === null} onCancel={() => setConfirm(null)} onConfirm={() => void change(confirm)}>
          {confirm.next === null
            ? `This removes the tag from ${confirm.old.count} currently tagged asset${confirm.old.count === 1 ? '' : 's'} and from the vocabulary. Assets are not deleted.`
            : `This changes the tag on ${confirm.old.count} currently tagged asset${confirm.old.count === 1 ? '' : 's'} to "${normalized(confirm.next)}".${targetExists ? ' The tags will be merged.' : ''}`}
        </ConfirmModal>
      )}
    </section>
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
