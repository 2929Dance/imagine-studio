import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowLeft, Coffee, ExternalLink } from 'lucide-react'
import { api } from '../lib/api'
import type { RenderServerHealth, RenderServers, SetupItem, SetupProfile, SetupStatus, TagChange, TagCount } from '../lib/api'
import {
  DEFAULT_COMFY_PORT, DEFAULT_LLM_PORT, DEFAULT_RENDER_INFO_PORT,
  buildServerUrls, parseHostInput, parseStoredServers,
} from '../lib/renderHost'
import { ConfirmModal } from '../components/ConfirmModal'
import { CopyButton } from '../components/CopyButton'
import { useI18n } from '../i18n/I18nProvider'
import { isLocale, languages } from '../i18n/messages'

const tabs = [{ id: 'models' }, { id: 'tags' }, { id: 'servers' }] as const
const VAST_LLM_URL = 'http://127.0.0.1:8080'
const VAST_COMFY_URL = 'http://127.0.0.1:8188'

type RenderLocation = 'local' | 'runpod' | 'vast'

function parseVastSsh(raw: string): { host: string; port: string } | null {
  const text = raw.trim()
  const withFlag = text.match(/(?:^|\s)-p\s+(\d{1,5})\s+(?:\S+@)?([A-Za-z0-9.:_-]+)/)
  if (withFlag) return { port: withFlag[1], host: withFlag[2] }
  const atHost = text.match(/@([A-Za-z0-9.:_-]+)/)
  if (atHost) return { host: atHost[1], port: '' }
  return null
}

function vastTunnelCommand(host: string, port: string) {
  const safeHost = /^[A-Za-z0-9.:_-]+$/.test(host) ? host : 'HOST'
  const safePort = /^\d{1,5}$/.test(port) ? port : 'PORT'
  return `ssh -p ${safePort} root@${safeHost} -L 8080:127.0.0.1:8080 -L 8188:127.0.0.1:8188 -L 8190:127.0.0.1:8190 -N`
}

export function Settings({ onClose, onTagsChanged }: { onClose: () => void; onTagsChanged: (change: TagChange) => void }) {
  const { locale, setLocale, t } = useI18n()
  const [tab, setTab] = useState<(typeof tabs)[number]['id']>('models')
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])

  return (
    <main className="setup settings">
      <div className="settings-head">
        <h2>{t('settings')}</h2>
        <button className="ghost" onClick={onClose}><ArrowLeft aria-hidden="true" /> {t('back')}</button>
      </div>
      <label className="settings-language">{t('language')}
        <select value={locale} onChange={(e) => { if (isLocale(e.target.value)) setLocale(e.target.value) }}>
          {Object.entries(languages).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0).map(([code, lang]) => <option key={code} value={code}>{lang.label}</option>)}
        </select>
      </label>
      <p className="hint">{t('partial')}</p>
      <section className="settings-notice" aria-label={t('legalNoticeTitle')}>
        <h3>{t('legalNoticeTitle')}</h3>
        <p>{t('legalNotice')}</p>
        <p>{t('warrantyNotice')}</p>
      </section>
      <div className="seg settings-tabs" role="tablist" aria-label={t('settingsSections')}>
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
            }}>{t(item.id)}</button>
        ))}
      </div>
      <div role="tabpanel" id="settings-panel-models" aria-labelledby="settings-tab-models" hidden={tab !== 'models'} tabIndex={0}>
        <ModelFiles onDone={onClose} />
      </div>
      <div role="tabpanel" id="settings-panel-tags" aria-labelledby="settings-tab-tags" hidden={tab !== 'tags'} tabIndex={0}>
        <TagManager onChanged={onTagsChanged} />
      </div>
      <div role="tabpanel" id="settings-panel-servers" aria-labelledby="settings-tab-servers" hidden={tab !== 'servers'} tabIndex={0}>
        <ServerSettings />
      </div>
      <footer className="settings-about" aria-label={t('aboutImagineStudio')}>
        <p>{t('aboutAuthor')}</p>
        <p className="settings-about-links">
          <a href="https://github.com/2929Dance/imagine-studio" target="_blank" rel="noreferrer">
            <ExternalLink aria-hidden="true" /> {t('githubRepo')}
          </a>
          <a href="https://ko-fi.com/2929dance" target="_blank" rel="noreferrer">
            <Coffee aria-hidden="true" /> {t('supportOnKofi')}
          </a>
        </p>
      </footer>
    </main>
  )
}

function ServerSettings() {
  const { t } = useI18n()
  const [servers, setServers] = useState<RenderServers | null>(null)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showToken, setShowToken] = useState(false)
  const [podId, setPodId] = useState('')
  const [renderLocation, setRenderLocation] = useState<RenderLocation>('local')
  const [health, setHealth] = useState<RenderServerHealth | null>(null)
  const [checkingHealth, setCheckingHealth] = useState(false)
  const [vastHost, setVastHost] = useState('')
  const [vastPort, setVastPort] = useState('')
  const [hostBase, setHostBase] = useState('http://127.0.0.1')
  const [llmBase, setLlmBase] = useState('http://127.0.0.1')
  const [comfyPort, setComfyPort] = useState(DEFAULT_COMFY_PORT)
  const [llmPort, setLlmPort] = useState(DEFAULT_LLM_PORT)
  const [customPorts, setCustomPorts] = useState(false)
  const [splitHosts, setSplitHosts] = useState(false)
  useEffect(() => {
    api.servers().then(value => {
      setServers(value)
      const runpod = value.comfy_url.includes('.proxy.runpod.net')
      const vast = value.comfy_url === VAST_COMFY_URL && value.llm_url === VAST_LLM_URL
      setRenderLocation(runpod ? 'runpod' : vast ? 'vast' : 'local')
      const match = value.comfy_url.match(/^https:\/\/([a-z0-9_-]+)-8188\.proxy\.runpod\.net$/i)
      if (match) setPodId(match[1])
      const parts = parseStoredServers(value.comfy_url, value.llm_url)
      setHostBase(parts.base)
      setLlmBase(parts.llmBase)
      setComfyPort(parts.comfyPort)
      setLlmPort(parts.llmPort)
      setCustomPorts(parts.customPorts)
      setSplitHosts(parts.splitHosts)
    }).catch((e) => setError((e as Error).message))
  }, [])
  const applyVastUrls = () => {
    if (!servers) return
    setServers({ ...servers, llm_url: VAST_LLM_URL, comfy_url: VAST_COMFY_URL })
    setHostBase('http://127.0.0.1')
    setLlmBase('http://127.0.0.1')
    setComfyPort(DEFAULT_COMFY_PORT)
    setLlmPort(DEFAULT_LLM_PORT)
    setCustomPorts(false)
    setSplitHosts(false)
    setSaved(false)
  }
  const applyHostToServers = (next: RenderServers): RenderServers | null => {
    if (renderLocation !== 'local') return next
    const built = buildServerUrls({
      base: hostBase, llmBase, comfyPort, llmPort, customPorts, splitHosts,
    })
    if (!built) return null
    return { ...next, ...built }
  }
  const save = async () => {
    if (!servers) return
    const payload = applyHostToServers(servers)
    if (!payload) {
      setError(t('invalidRenderHost'))
      return
    }
    setBusy(true)
    setError(null)
    setSaved(false)
    try {
      const savedServers = await api.saveServers(payload)
      setServers(savedServers)
      const parts = parseStoredServers(savedServers.comfy_url, savedServers.llm_url)
      setHostBase(parts.base)
      setLlmBase(parts.llmBase)
      setComfyPort(parts.comfyPort)
      setLlmPort(parts.llmPort)
      setCustomPorts(parts.customPorts)
      setSplitHosts(parts.splitHosts)
      setSaved(true)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const checkHealth = async () => {
    setCheckingHealth(true)
    setError(null)
    try {
      setHealth(await api.serverHealth())
    } catch (e) {
      setHealth(null)
      setError((e as Error).message)
    } finally {
      setCheckingHealth(false)
    }
  }
  return (
    <section>
      <h3>{t('servers')}</h3>
      <p className="hint">{t('serversHelp')}</p>
      {error && <p className="error" role="alert">{error}</p>}
      {servers ? (
        <form className="settings-servers" onSubmit={(e) => { e.preventDefault(); void save() }}>
          <label>{t('renderLocation')}
            <select value={renderLocation} disabled={busy}
              onChange={(e) => {
                const next = e.target.value as RenderLocation
                setRenderLocation(next)
                if (next === 'vast') applyVastUrls()
                else if (next === 'local' && servers) {
                  const parts = parseStoredServers(servers.comfy_url, servers.llm_url)
                  setHostBase(parts.base)
                  setLlmBase(parts.llmBase)
                  setComfyPort(parts.comfyPort)
                  setLlmPort(parts.llmPort)
                  setCustomPorts(parts.customPorts)
                  setSplitHosts(parts.splitHosts)
                }
              }}>
              <option value="local">{t('localRendering')}</option>
              <option value="runpod">{t('runpodRendering')}</option>
              <option value="vast">{t('vastRendering')}</option>
            </select>
          </label>
          {renderLocation === 'vast' && (
            <>
              <p className="hint">{t('vastHelp')}</p>
              <label>{t('vastSshHost')}
                <input value={vastHost} disabled={busy} autoComplete="off" spellCheck={false}
                  placeholder="ssh -p 50983 root@203.0.113.10"
                  onChange={(e) => {
                    const value = e.target.value
                    const parsed = /ssh|@|\s-p\s/.test(value) ? parseVastSsh(value) : null
                    if (parsed) {
                      setVastHost(parsed.host)
                      if (parsed.port) setVastPort(parsed.port)
                    } else {
                      setVastHost(value.trim())
                    }
                  }} />
              </label>
              <label>{t('vastSshPort')}
                <input value={vastPort} disabled={busy} inputMode="numeric" pattern="[0-9]*"
                  placeholder="50983"
                  onChange={(e) => setVastPort(e.target.value.replace(/\D/g, '').slice(0, 5))} />
              </label>
              <div className="vast-tunnel">
                <div>
                  <span className="hint">{t('vastTunnelLabel')}</span>
                  <code>{vastTunnelCommand(vastHost, vastPort)}</code>
                  <p className="hint">{t('vastTunnelHint')}</p>
                </div>
                <CopyButton text={vastTunnelCommand(vastHost, vastPort)} />
              </div>
              <button type="button" disabled={busy} onClick={applyVastUrls}>{t('useVastUrls')}</button>
            </>
          )}
          {renderLocation === 'runpod' && (
            <label>{t('runpodPodId')}
              <div style={{ display: 'flex', gap: 8 }}>
                <input value={podId} disabled={busy} pattern="[A-Za-z0-9_-]+"
                  placeholder="iverf11qnsfbbj"
                  onChange={(e) => setPodId(e.target.value.trim())} />
                <button type="button" disabled={busy || !/^[A-Za-z0-9_-]+$/.test(podId)} onClick={() => {
                  setServers({
                    ...servers,
                    comfy_url: `https://${podId}-8188.proxy.runpod.net`,
                    llm_url: `https://${podId}-8080.proxy.runpod.net`,
                  })
                  setSaved(false)
                }}>{t('useRunpodPod')}</button>
              </div>
            </label>
          )}
          {renderLocation === 'local' && <>
            <label>{t('renderHostUrl')}
              <input type="url" required value={hostBase} disabled={busy}
                placeholder={t('renderHostUrlPlaceholder')}
                onChange={(e) => {
                  const parsed = parseHostInput(e.target.value)
                  if (parsed) {
                    setHostBase(parsed.base)
                    if (parsed.port && parsed.port !== '80' && parsed.port !== '443'
                      && parsed.port !== DEFAULT_COMFY_PORT) {
                      setComfyPort(parsed.port)
                      setCustomPorts(true)
                    }
                  } else {
                    setHostBase(e.target.value)
                  }
                  setSaved(false)
                }} />
            </label>
            {!customPorts && (
              <p className="hint">{t('derivedPortsHint', {
                comfy: DEFAULT_COMFY_PORT, llm: DEFAULT_LLM_PORT, info: DEFAULT_RENDER_INFO_PORT,
              })}</p>
            )}
            <label className="settings-check">
              <input type="checkbox" checked={customPorts} disabled={busy}
                onChange={(e) => {
                  const on = e.target.checked
                  setCustomPorts(on)
                  if (!on) {
                    setComfyPort(DEFAULT_COMFY_PORT)
                    setLlmPort(DEFAULT_LLM_PORT)
                    setSplitHosts(false)
                    setLlmBase(hostBase)
                  }
                  setSaved(false)
                }} />
              <span>{t('customizePorts')}</span>
            </label>
            {customPorts && <>
              <label>{t('comfyPort')}
                <input inputMode="numeric" pattern="[0-9]*" required value={comfyPort} disabled={busy}
                  onChange={(e) => { setComfyPort(e.target.value.replace(/\D/g, '').slice(0, 5)); setSaved(false) }} />
              </label>
              <label>{t('llmPort')}
                <input inputMode="numeric" pattern="[0-9]*" required value={llmPort} disabled={busy}
                  onChange={(e) => { setLlmPort(e.target.value.replace(/\D/g, '').slice(0, 5)); setSaved(false) }} />
              </label>
              {splitHosts && (
                <label>{t('llmHostUrl')}
                  <input type="url" required value={llmBase} disabled={busy}
                    placeholder={t('renderHostUrlPlaceholder')}
                    onChange={(e) => {
                      const parsed = parseHostInput(e.target.value)
                      setLlmBase(parsed ? parsed.base : e.target.value)
                      setSaved(false)
                    }} />
                </label>
              )}
            </>}
          </>}
          <label>{t('renderToken')}
            <div style={{ display: 'flex', gap: 8 }}>
              <input type={showToken ? 'text' : 'password'} value={servers.render_token} disabled={busy}
                minLength={servers.render_token ? 32 : undefined}
                placeholder={t('renderTokenPlaceholder')}
                onChange={(e) => { setServers({ ...servers, render_token: e.target.value }); setSaved(false) }} />
              <button type="button" disabled={busy} onClick={() => setShowToken(v => !v)}>
                {showToken ? t('hide') : t('show')}
              </button>
              <CopyButton text={servers.render_token} />
              <button type="button" disabled={busy} onClick={() => {
                const bytes = crypto.getRandomValues(new Uint8Array(32))
                setServers({ ...servers, render_token: Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('') })
                setSaved(false)
              }}>{t('generateToken')}</button>
            </div>
          </label>
          <div className="server-health">
            <button type="button" disabled={checkingHealth || busy} onClick={() => void checkHealth()}>
              {checkingHealth ? t('checkingHealth') : t('checkHealth')}
            </button>
            {health && <p className="hint">
              ComfyUI: <b className={health.comfy_ok ? 'ok' : 'bad'}>{t(health.comfy_ok ? 'online' : 'offline')}</b>
              {' · '}llama.cpp: <b className={health.llm_ok ? 'ok' : 'bad'}>{t(health.llm_ok ? 'online' : 'offline')}</b>
              {' · '}render info: <b className={health.info_ok ? 'ok' : 'bad'}>{t(health.info_ok ? 'online' : 'offline')}</b>
            </p>}
          </div>
          <button type="submit" disabled={busy}>{t('save')}</button>
          {saved && <p className="hint" role="status">{t('serversSaved')}</p>}
        </form>
      ) : !error && <p className="hint">{t('loading')}</p>}
    </section>
  )
}

function TagManager({ onChanged }: { onChanged: (change: TagChange) => void }) {
  const { t: tMsg } = useI18n()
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
      <h3>{tMsg('tags')}</h3>
      <p className="hint">{tMsg('tagHelp')}</p>
      <form className="tag-manage-form" onSubmit={(e) => { e.preventDefault(); void add() }}>
        <input aria-label={tMsg('newTag')} placeholder={tMsg('newTag')} maxLength={32} value={newTag} onChange={(e) => setNewTag(e.target.value)} disabled={busy} />
        <button type="submit" disabled={busy || !normalized(newTag)}>{tMsg('addTag')}</button>
      </form>
      <input className="tag-manage-search" aria-label={tMsg('searchTags')} placeholder={tMsg('searchTags')} value={search} onChange={(e) => setSearch(e.target.value)} />
      {error && <p className="error" role="alert">{error}</p>}
      {tags === null ? <p className="hint">{tMsg(error ? 'tagsFailed' : 'loadingTags')}</p>
        : visible.length === 0 ? <p className="hint">{tMsg(tags.length ? 'noMatchingTags' : 'noTags')}</p>
          : <ul className="tag-manage-list">
              {visible.map((t) => (
                <li key={t.tag}>
                  {editing === t.tag ? (
                    <form className="tag-manage-form" onSubmit={(e) => {
                      e.preventDefault()
                      if (normalized(name) && normalized(name) !== t.tag) setConfirm({ old: t, next: name })
                    }}>
                      <input aria-label={tMsg('renameNamed', { name: t.tag })} maxLength={32} value={name} onChange={(e) => setName(e.target.value)} disabled={busy} autoFocus />
                      <button type="submit" disabled={busy || !normalized(name) || normalized(name) === t.tag}>{tMsg('save')}</button>
                      <button type="button" disabled={busy} onClick={() => setEditing(null)}>{tMsg('cancel')}</button>
                    </form>
                  ) : (
                    <>
                      <span className="tag-manage-name">{t.tag}</span>
                      <span className="hint">{tMsg('assetCount', { count: t.count })}</span>
                      <button disabled={busy} onClick={() => { setEditing(t.tag); setName(t.tag) }} aria-label={tMsg('renameNamed', { name: t.tag })}>{tMsg('rename')}</button>
                      <button className="danger" disabled={busy} onClick={() => setConfirm({ old: t, next: null })} aria-label={tMsg('deleteNamed', { name: t.tag })}>{tMsg('delete')}</button>
                    </>
                  )}
                </li>
              ))}
            </ul>}
      {confirm && (
        <ConfirmModal title={tMsg(confirm.next === null ? 'deleteTagTitle' : 'renameTagTitle', { name: confirm.old.tag })}
          confirmLabel={tMsg(confirm.next === null ? 'deleteTag' : targetExists ? 'mergeTags' : 'renameTag')}
          danger={confirm.next === null} onCancel={() => setConfirm(null)} onConfirm={() => void change(confirm)}>
          {confirm.next === null
            ? tMsg('deleteTagDescription', { count: confirm.old.count })
            : tMsg(targetExists ? 'mergeTagDescription' : 'renameTagDescription', { count: confirm.old.count, name: normalized(confirm.next) })}
        </ConfirmModal>
      )}
    </section>
  )
}

function ModelFiles({ onDone }: { onDone: () => void }) {
  const { locale, t } = useI18n()
  const gb = (n: number) => n >= 1e9
    ? `${new Intl.NumberFormat(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(n / 1e9)} GB`
    : `${new Intl.NumberFormat(locale).format(Math.max(1, Math.round(n / 1e6)))} MB`
  const label = (i: SetupItem) => {
    if (i.status === 'present') return t('installed')
    if (i.status === 'remote') return t('onRenderingMachine')
    if (i.status === 'downloading') return i.total ? `${new Intl.NumberFormat(locale, { style: 'percent' }).format(Math.floor(i.bytes / i.total * 100) / 100)} · ${gb(i.bytes)} / ${gb(i.total)}` : gb(i.bytes)
    if (i.status === 'queued') return t('queued')
    if (i.status === 'error') return i.error ?? t('failed')
    return t(i.needs_token ? 'needsToken' : 'missing')
  }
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

  const pick = async (p: SetupProfile) => {
    setError(null)
    try {
      setSt(await api.saveSetupProfile(p))
      setProfile(p)
    } catch (e) {
      setError((e as Error).message)
    }
  }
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
      <h3>{t('models')}</h3>
      <p className="hint">{st?.downloads_enabled === false ? t('profileWebOnly') : t('modelHelp', { path: 'models' })}</p>
      <div className="setup-profile">
        {(['sfw', 'nsfw'] as const).map((p) => (
          <button key={p} className={profile === p ? 'on' : ''} disabled={!st || st.running} onClick={() => void pick(p)}>{p.toUpperCase()}</button>
        ))}
        <span className="hint">{t(profile === 'nsfw' ? 'profileNsfw' : 'profileSfw')}</span>
      </div>
      {st?.downloads_enabled !== false && needsToken && (
        <label className="setup-token">
          <span className="hint">{t('tokenHelp')}</span>
          <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder={t('token')} autoComplete="off" />
        </label>
      )}
      <ul className="setup-items">
        {st?.items.map((i) => (
          <li key={i.id} className={`${i.status}${open === i.id ? ' open' : ''}`}>
            <div className="setup-row" role="button" tabIndex={0} title={t('fileLocation')}
              onClick={() => setOpen(open === i.id ? null : i.id)}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpen(open === i.id ? null : i.id) } }}>
              <span className="setup-name" title={i.id}>{i.note || i.id}</span>
              <span className={i.status === 'error' || i.needs_token ? 'error' : 'hint'}>{label(i)}</span>
            </div>
            {open === i.id && (
              <dl className="setup-detail">
                <dt>{t('fileName')}</dt><dd><code>{i.id.split('/').pop()}</code></dd>
                <dt>{t('folder')}</dt><dd><code>models/{i.id.includes('/') ? i.id.slice(0, i.id.lastIndexOf('/')) : ''}</code></dd>
                <dt>{t('modelCredit')}</dt><dd><a href={i.url} target="_blank" rel="noreferrer">{i.url}</a></dd>
              </dl>
            )}
            {i.status === 'downloading' && <progress value={i.total ? i.bytes / i.total : undefined} max={1} />}
          </li>
        ))}
      </ul>
      {error && <p className="error">{error}</p>}
      {restart && !st?.running && (
        <p className="setup-restart"><b>{t('restartRequired')}</b> {t('restartHelp')}</p>
      )}
      {st?.downloads_enabled !== false && <div className="setup-actions">
        {st?.running
          ? <button onClick={cancel}>{t('cancel')}</button>
          : st?.ready
            ? <button className="primary" onClick={onDone}>{t('done')}</button>
            : <>
                <button className="primary" disabled={!st || !missing.length} onClick={start}>{t(failed ? 'retryFiles' : 'downloadFiles', { count: missing.length })}</button>
                <button className="ghost" onClick={onDone}>{t('skip')}</button>
              </>}
      </div>}
    </section>
  )
}
