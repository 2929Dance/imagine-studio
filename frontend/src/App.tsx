import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUp, Play, Settings as SettingsIcon, X } from 'lucide-react'
import { api, defaultRequest } from './lib/api'
import type { AssetNode, Capabilities, Job, JobCreate, TagChange } from './lib/api'
import { Focus } from './pages/Focus'
import { Gallery } from './pages/Gallery'
import { JobCard } from './components/JobCard'
import { PromptBar } from './components/PromptBar'
import { PromptPanel } from './components/PromptPanel'
import { Reel } from './pages/Reel'
import { Settings } from './pages/Settings'
import { useI18n } from './i18n/I18nProvider'
import { statusLabel } from './i18n/messages'
import { jobPrompt } from './lib/presets'
import { pruneDeletedAsset, setCachedRating } from './lib/gallery'
import { useDismissed } from './hooks/useDismissed'
import './App.css'

const GALLERY_PAGE = 30 // matches the server's default page size in api.gallery

const parseRoute = () => /^#\/a\/([\w-]+)/.exec(window.location.hash)?.[1] ?? null
const parseFocusJob = () => /^#\/a\/[\w-]+\?j=([\w-]+)/.exec(window.location.hash)?.[1] ?? null
const parseJobRoute = () => /^#\/j\/([\w-]+)/.exec(window.location.hash)?.[1] ?? null
const parseReel = () => window.location.hash.split('?')[0] === '#/reel'
const parseSettings = () => ['#/settings', '#/setup'].includes(window.location.hash) // #/setup is the page's old address

export default function App() {
  const { locale, t } = useI18n()
  const [route, setRoute] = useState<string | null>(parseRoute)
  const [jobRoute, setJobRoute] = useState<string | null>(parseJobRoute)
  const [focusJob, setFocusJob] = useState<string | null>(parseFocusJob)
  const [reel, setReel] = useState(parseReel)
  const [settings, setSettings] = useState(parseSettings)
  const [modelsMissing, setModelsMissing] = useState(false)
  const [reelQuery, setReelQuery] = useState('')
  const mainRef = useRef<HTMLElement>(null)
  const galleryScroll = useRef(0)
  const [showTop, setShowTop] = useState(false)  // the jump-to-top button appears once the gallery is scrolled
  const [caps, setCaps] = useState<Capabilities | null>(null)
  const [req, setReq] = useState<JobCreate>(() => defaultRequest('image'))
  const [promptOpen, setPromptOpen] = useState(false)
  const [jobs, setJobs] = useState<Job[]>([])
  const [dismissed, dismiss] = useDismissed()
  const [pct, setPct] = useState<Record<string, number>>({})
  const [items, setItems] = useState<AssetNode[]>([])
  const [older, setOlder] = useState<AssetNode[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [tick, setTick] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const refreshJobs = useCallback(() => api.listJobs().then(setJobs).catch(() => {}), [])
  const gallerySeq = useRef(0)
  const olderLoaded = useRef(false)
  const refreshGallery = useCallback(() => {
    const seq = ++gallerySeq.current
    return api.gallery().then((g) => {
      if (seq !== gallerySeq.current) return // a newer request is in flight; drop the stale response
      setItems(g)
      if (!olderLoaded.current) setHasMore(g.length >= GALLERY_PAGE)
      setTick((t) => t + 1)
    }).catch(() => {})
  }, [])

  const loadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return
    const all = [...items, ...older]
    const last = all[all.length - 1]
    if (!last) return
    setLoadingMore(true)
    const seq = gallerySeq.current
    try {
      const page = await api.gallery(last.activity ?? last.created_at)
      if (seq !== gallerySeq.current) return
      olderLoaded.current = true
      setOlder((o) => [...o, ...page])
      setHasMore(page.length >= GALLERY_PAGE)
    } catch { /* keep the button so the user can retry */ } finally { setLoadingMore(false) }
  }, [items, older, hasMore, loadingMore])

  // prune all cached pages immediately; the current-page refetch then confirms the optimistic tree
  const pruneOlder = useCallback((id: string) => {
    for (const job of jobs) {
      if (job.renders.some((render) => render.asset_ids.includes(id))) dismiss(job.id)
    }
    setItems((nodes) => pruneDeletedAsset(nodes, id))
    setOlder((nodes) => pruneDeletedAsset(nodes, id))
  }, [jobs, dismiss])
  const cacheRating = useCallback((id: string, rating: -1 | 0 | 1) => {
    setItems((nodes) => setCachedRating(nodes, id, rating))
    setOlder((nodes) => setCachedRating(nodes, id, rating))
  }, [])

  // items that also appear in the first page (e.g. a re-fetched root) are shown once
  const shown = (() => {
    const ids = new Set(items.map((a) => a.id))
    return [...items, ...older.filter((a) => !ids.has(a.id))]
  })()

  useEffect(() => {
    const onHash = () => { setRoute(parseRoute()); setJobRoute(parseJobRoute()); setFocusJob(parseFocusJob()); setReel(parseReel()); setSettings(parseSettings()) }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  // missing models: send the user to the settings page once per session, then keep a reminder in the header
  useEffect(() => {
    if (settings) return
    api.setup().then((s) => {
      setModelsMissing(!s.ready)
      if (!s.ready && !sessionStorage.getItem('setup-skipped') && window.location.hash.replace('#', '') in { '': 1, '/': 1 }) window.location.hash = '#/settings'
    }).catch(() => {})
  }, [settings])

  useEffect(() => {
    const loadCaps = () => api.capabilities().then(setCaps).catch(() => setCaps(null))
    loadCaps()
    refreshJobs()
    const t = setInterval(loadCaps, 10000)
    const es = new EventSource('/api/events')
    let galleryRequested = false
    es.addEventListener('asset', refreshGallery)
    es.addEventListener('job', refreshJobs)
    // events are lost while the stream is down, so resync whenever it (re)connects
    es.onopen = () => { galleryRequested = true; refreshJobs(); refreshGallery() }
    es.onerror = () => { if (!galleryRequested) { galleryRequested = true; refreshGallery() } }
    es.addEventListener('progress', (e) => {
      const d = JSON.parse((e as MessageEvent).data) as { id: string; pct: number }
      setPct((p) => ({ ...p, [d.id]: d.pct }))
    })
    return () => { clearInterval(t); es.close() }
  }, [refreshJobs, refreshGallery])

  const open = (id: string | null) => { window.location.hash = id ? `#/a/${id}` : '#/' }
  // the gallery keeps its own filters; a request is a new object each time, so choosing the same tag again still applies
  const [tagRequest, setTagRequest] = useState<{ tag: string } | null>(null)
  const [tagChange, setTagChange] = useState<TagChange | null>(null)
  const filterByTag = (tag: string) => { galleryScroll.current = 0; setTagRequest({ tag }); open(null) }
  const tagsChanged = (change: TagChange) => {
    setTagChange(change)
    olderLoaded.current = false
    setOlder([])
    void refreshGallery()
  }

  // also resync when a job finishes, in case its asset event was missed
  const finishedKey = jobs.filter((j) => j.status === 'done' || j.status === 'failed').map((j) => j.id).join()
  useEffect(() => { refreshGallery() }, [finishedKey, refreshGallery])

  const submit = async (r: JobCreate = req, follow = true) => {
    setBusy(true)
    setError(null)
    try {
      const job = await api.createJob({ ...r, source_asset_id: null })
      setReq({ ...req, reuse_enhanced_prompt: null, parent_id: null })
      await refreshJobs()
      if (follow) window.location.hash = `#/j/${job.id}`
    } catch (e) {
      setError((e as Error).message)
      setPromptOpen(true)
    } finally {
      setBusy(false)
    }
  }

  const goToJob = (j: Job) => {
    const anchor = j.request.source_asset_id ?? j.request.post_of
    window.location.hash = anchor ? `#/a/${anchor}?j=${j.id}` : `#/j/${j.id}`
  }

  const visible = jobs
    .filter((j) => j.status === 'queued' || j.status === 'running' || (j.status === 'failed' && !dismissed.has(j.id)))
    .sort((a, b) => a.created_at.localeCompare(b.created_at))

  // a job started from the top page: show it live, then jump to its first result
  const watched = jobRoute ? jobs.find((j) => j.id === jobRoute) ?? null : null
  const firstResult = watched?.status === 'done' ? watched.renders.flatMap((r) => r.asset_ids)[0] : undefined
  useEffect(() => {
    if (firstResult) window.location.replace(`#/a/${firstResult}`)
  }, [firstResult])

  const onGallery = !reel && !jobRoute && !route && !settings
  // the gallery stays mounted (hidden) while another view is open, so its filters, pages and scroll position survive
  useLayoutEffect(() => {
    if (onGallery && mainRef.current) mainRef.current.scrollTop = galleryScroll.current
  }, [onGallery])

  return (
    <div className="shell">
      <header>
        <h1 onClick={() => open(null)}>Imagine Studio</h1>
        <div className="active-jobs">
          {visible.map((j) => (
            <div key={j.id} className={`job-chip ${j.status}`}>
              <button className="ghost" title={jobPrompt(j)} onClick={() => goToJob(j)}>
                <span className="kind">{t(j.request.kind)}</span>
                <span className="job-prompt">{jobPrompt(j)}</span>
                <span className="stage">{j.status === 'running' ? `${statusLabel(locale, j.stage)} ${new Intl.NumberFormat(locale, { style: 'percent' }).format(pct[j.id] ?? j.progress)}` : statusLabel(locale, j.status)}</span>
              </button>
              {(j.status === 'queued' || j.status === 'running') && (
                <button className="ghost" title={t('cancel')} aria-label={t('cancel')} onClick={() => api.cancel(j.id).catch(() => {})}><X aria-hidden="true" /></button>
              )}
              {j.status === 'failed' && (
                <button className="ghost" title={t('dismiss')} aria-label={t('dismiss')} onClick={() => dismiss(j.id)}><X aria-hidden="true" /></button>
              )}
            </div>
          ))}
        </div>
        <button type="button" className="reel-btn" title={t('watchRandom')} onClick={() => { window.location.hash = reelQuery ? `#/reel?${reelQuery}` : '#/reel' }}><Play aria-hidden="true" /> {t('reel')}</button>
        <button type="button" className={`ghost settings-btn ${settings ? 'on' : ''}`} title={t('settings')} aria-label={t('settings')}
          onClick={() => { window.location.hash = settings ? '#/' : '#/settings' }}><SettingsIcon aria-hidden="true" /></button>
        <div className="health">
          {modelsMissing && !settings && <a className="btn setup-link" href="#/settings" title={t('someModelsMissing')}>{t('modelsMissing')}</a>}
          <span className={caps?.comfy_ok && caps.llm_ok ? 'ok' : 'bad'} title={t('serviceStatus', { comfy: t(caps?.comfy_ok ? 'online' : 'offline'), llm: t(caps?.llm_ok ? 'online' : 'offline') })}>
            {t(!caps ? 'backendOffline' : !caps.comfy_ok ? 'comfyDown' : !caps.llm_ok ? 'llmDown' : 'backendReady')}
          </span>
        </div>
      </header>

      {settings ? (
        <Settings onTagsChanged={tagsChanged} onClose={() => { sessionStorage.setItem('setup-skipped', '1'); window.location.hash = '#/' }} />
      ) : reel ? (
        <Reel onClose={() => open(null)} onOpen={open} />
      ) : jobRoute ? (
        <div className="focus">
          <div className="focus-body">
            <nav className="derived"><button className="ghost back" onClick={() => open(null)}><ArrowLeft aria-hidden="true" /> {t('all')}</button></nav>
            <section className="stage-pane">
              {watched
                ? <JobCard job={watched} onFinished={() => { refreshJobs(); refreshGallery() }} part="media" />
                : <p className="hint">{t('loadingJob')}</p>}
              {watched?.status === 'failed' && <button className="ghost" onClick={() => open(null)}>{t('back')}</button>}
            </section>
            <aside className="side">
              {watched && <JobCard key={watched.id} job={watched} onFinished={() => {}} part="info" caps={caps} />}
            </aside>
          </div>
        </div>
      ) : route ? (
        <Focus key={`${route}${focusJob ?? ''}`} rootId={route} initialJob={focusJob} tick={tick} caps={caps} jobs={jobs} onBack={() => open(null)} onJobsChanged={refreshJobs} onAssetsChanged={refreshGallery} onDeleted={pruneOlder} onRated={cacheRating} onTagFilter={filterByTag}
          onRemixToHome={(r) => { setReq(r); setError(null); setPromptOpen(true); open(null) }} />
      ) : null}
      {(
        <div style={{ display: onGallery ? 'contents' : 'none' }}>
          <main ref={mainRef} onScroll={(e) => {
            const top = e.currentTarget.scrollTop
            if (onGallery) { galleryScroll.current = top; setShowTop(top > 400) }
          }}>
            {showTop && (
              <div className="to-top">
                <button type="button" title={t('backToTop')} aria-label={t('backToTop')}
                  onClick={() => { galleryScroll.current = 0; mainRef.current?.scrollTo({ top: 0, behavior: 'smooth' }) }}>
                  <ArrowUp aria-hidden="true" /> {t('backToTop')}
                </button>
              </div>
            )}
            <Gallery items={shown} jobs={jobs} pct={pct} onOpenJob={goToJob} tagRequest={tagRequest} tagChange={tagChange} onOpen={(a) => open(a.id)} hasMore={hasMore} loading={loadingMore} onMore={loadMore} onChanged={refreshGallery} onDeleted={pruneOlder} onReelQuery={setReelQuery} />
          </main>
          <PromptPanel open={promptOpen} onToggle={() => setPromptOpen((v) => !v)}>
            <PromptBar req={req} setReq={setReq} caps={caps} source={null} kinds={['image', 'video']}
              onSubmit={submit} busy={busy} error={error} />
          </PromptPanel>
        </div>
      )}
    </div>
  )
}
