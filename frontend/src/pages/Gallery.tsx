import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import type { Asset, AssetNode, DeleteResult, Job, TagChange } from '../lib/api'
import { BulkDeleteModal } from '../components/BulkDeleteModal'
import { dayKey, dayLabel } from '../lib/dates'
import { countFilters, FilterMenu, NO_FILTERS, periodRange } from '../components/FilterMenu'
import type { Filters } from '../components/FilterMenu'
import { latest } from '../lib/presets'
import { useAwaitingResults } from '../hooks/useAwaitingResults'
import { PlaceholderTile, Tile } from '../components/Tile'
import { useI18n } from '../i18n/I18nProvider'

interface GalleryProps {
  items: AssetNode[]
  jobs: Job[]
  pct: Record<string, number>
  onOpenJob: (j: Job) => void
  tagRequest?: { tag: string } | null
  tagChange?: TagChange | null
  onOpen: (a: AssetNode) => void
  hasMore: boolean
  loading: boolean
  onMore: () => void
  onChanged: () => void
  onDeleted: (id: string) => void
  onReelQuery?: (query: string) => void
}

export function Gallery({ items: rootItems, jobs, pct, onOpenJob, tagRequest, tagChange, onOpen, hasMore: rootHasMore, loading: rootLoading, onMore: rootMore, onChanged, onDeleted, onReelQuery }: GalleryProps) {
  const { locale, t } = useI18n()
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const { rating: filter, kind, tag, character } = filters
  const [selecting, setSelecting] = useState(false)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [confirm, setConfirm] = useState<{ ids: string[]; plan: DeleteResult } | null>(null)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const [view, setView] = useState<'stacked' | 'flat'>(() => (localStorage.getItem('galleryView') === 'flat' ? 'flat' : 'stacked'))
  const [previewAll, setPreviewAll] = useState(false)
  const [chars, setChars] = useState<{ name: string; count: number }[]>([])
  useEffect(() => { api.characters().then(setChars).catch(() => {}) }, [version])
  const [allTags, setAllTags] = useState<{ tag: string; count: number }[]>([])
  useEffect(() => { api.tags().then(setAllTags).catch(() => {}) }, [version])
  const [flat, setFlat] = useState<Asset[]>([])
  const [flatMore, setFlatMore] = useState(false)
  const [flatLoading, setFlatLoading] = useState(false)
  // a tag picked elsewhere (the focus view) replaces whatever filters were set
  useEffect(() => {
    if (!tagRequest) return
    setFilters({ ...NO_FILTERS, tag: tagRequest.tag })
    setPicked(new Set())
    setSelecting(false)
  }, [tagRequest])
  useEffect(() => {
    if (!tagChange) return
    setVersion((v) => v + 1)
    if (tagChange.old) setFilters((f) => f.tag === tagChange.old ? { ...f, tag: tagChange.next ?? '' } : f)
  }, [tagChange])

  // flat view (or a rating filter) lists every matching image/video on its own, derived ones included
  const filtered = countFilters(filters) > 0
  const flatMode = view === 'flat' || filtered
  const ratingArg = filter === 'all' ? null : filter
  const tagArg = tag || undefined
  const charArg = character || undefined
  // the reel is opened from the top bar, so it gets the filters the reel understands
  useEffect(() => {
    const q = new URLSearchParams()
    if (ratingArg !== null) q.set('rating', String(ratingArg))
    if (tagArg) q.set('tag', tagArg)
    if (charArg) q.set('character', charArg)
    onReelQuery?.(q.toString())
  }, [ratingArg, tagArg, charArg, onReelQuery])
  const kindArg = kind === 'all' ? undefined : kind
  const { period, from, to } = filters
  useEffect(() => {
    if (!flatMode) return
    let stale = false
    setFlatLoading(true)
    api.flat({ rating: ratingArg, kind: kindArg, tag: tagArg, character: charArg, ...periodRange({ period, from, to }) }).then((p) => { if (!stale) { setFlat(p); setFlatMore(p.length >= 50) } }).catch(() => {})
      .finally(() => { if (!stale) setFlatLoading(false) })
    return () => { stale = true }
  }, [flatMode, ratingArg, kindArg, tagArg, charArg, period, from, to, version])
  const moreFlat = () => {
    if (!flatMode || flatLoading || !flat.length) return
    setFlatLoading(true)
    api.flat({ rating: ratingArg, kind: kindArg, tag: tagArg, character: charArg, ...periodRange({ period, from, to }), before: flat[flat.length - 1].created_at })
      .then((p) => { setFlat((f) => [...f, ...p]); setFlatMore(p.length >= 50) }).catch(() => {}).finally(() => setFlatLoading(false))
  }

  const items: AssetNode[] = flatMode ? flat.map((a) => ({ ...a, children: [] })) : rootItems
  const hasMore = flatMode ? flatMore : rootHasMore
  const loading = flatMode ? flatLoading : rootLoading
  const onMore = flatMode ? moreFlat : rootMore

  const toggle = (a: AssetNode) => {
    if (deleteBusy) return
    setPicked((s) => { const n = new Set(s); if (n.has(a.id)) n.delete(a.id); else n.add(a.id); return n })
  }
  const stopSelecting = () => { setSelecting(false); setPicked(new Set()); setDeleteError(null) }
  const askDelete = async () => {
    if (!picked.size || deleteBusy) return
    const ids = [...picked]
    setDeleteBusy(true)
    setDeleteError(null)
    try { setConfirm({ ids, plan: await api.deleteMany(ids, true) }) } catch (e) { setDeleteError((e as Error).message) }
    finally { setDeleteBusy(false) }
  }
  const doDelete = async () => {
    if (!confirm || deleteBusy) return
    const { ids, plan } = confirm
    setConfirm(null)
    setDeleteBusy(true)
    setDeleteError(null)
    try {
      await api.deleteMany(ids, false, plan.liked_ids)
      ids.forEach(onDeleted)
      stopSelecting()
      setVersion((v) => v + 1)
      onChanged()
    } catch (e) { setDeleteError((e as Error).message) }
    finally { setDeleteBusy(false) }
  }
  const [size, setSize] = useState(() => Number(localStorage.getItem('cardSize')) || 200)
  const sentinel = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = sentinel.current
    if (!el || !hasMore || loading) return
    const io = new IntersectionObserver((e) => { if (e[0].isIntersecting) onMore() }, { rootMargin: '600px' })
    io.observe(el)
    return () => io.disconnect()
  }, [hasMore, loading, onMore, items.length])

  // new roots that do not exist yet (no source asset); a filter would not apply to them, so they are hidden then.
  // A finished job keeps its card until its result is in the list, so the card is swapped for the tile in one step.
  const have = new Set<string>()
  const collect = (n: AssetNode) => { have.add(n.id); n.children.forEach(collect) }
  items.forEach(collect)
  const awaiting = useAwaitingResults(jobs, have)
  const upcoming = filtered ? [] : jobs
    .filter((j) => !j.request.source_asset_id && !j.request.post_of && (j.status === 'queued' || j.status === 'running' || awaiting.has(j.id)))
    .sort((a, b) => b.created_at.localeCompare(a.created_at))

  const sections: { key: string; label: string; full: string; tiles: AssetNode[] }[] = []
  for (const { a } of items.map((a) => ({ a, t: latest(a) })).sort((x, y) => y.t - x.t)) {
    const t = latest(a)
    const key = dayKey(t)
    let s = sections[sections.length - 1]
    if (!s || s.key !== key) sections.push((s = { key, label: dayLabel(t, locale), full: new Date(t).toLocaleDateString(locale, { dateStyle: 'full' }), tiles: [] }))
    s.tiles.push(a)
  }

  const now = Date.now()
  if (upcoming.length && sections[0]?.key !== dayKey(now)) {
    sections.unshift({ key: dayKey(now), label: dayLabel(now, locale), full: new Date(now).toLocaleDateString(locale, { dateStyle: 'full' }), tiles: [] })
  }
  const placeholders = (key: string) => (key === dayKey(now) ? upcoming : [])

  return (
    <div style={{ '--card': `${size}px` } as React.CSSProperties}>
      <div className="gallery-tools">
        <FilterMenu value={filters} onChange={(f) => { setFilters(f); setPicked(new Set()) }} characters={chars} tags={allTags} />
        <div className="seg" role="group" aria-label={t('view')} title={filtered ? t('filteredFlat') : undefined}>
          {(['stacked', 'flat'] as const).map((v) => (
            <button type="button" key={v} className={(filtered ? 'flat' : view) === v ? 'on' : ''} disabled={filtered}
              onClick={() => { setView(v); setPicked(new Set()); localStorage.setItem('galleryView', v) }}>{t(v)}</button>
          ))}
        </div>
        <button type="button" className={`chip ${previewAll ? 'open' : ''}`} title={t('previewAllHelp')}
          onClick={() => setPreviewAll((v) => !v)}>{t(previewAll ? 'stopPreviews' : 'previewAll')}</button>
        <div className="tool-group">
          <button type="button" className={`chip ${selecting ? 'open' : ''}`} disabled={deleteBusy} onClick={() => (selecting ? stopSelecting() : setSelecting(true))}>
            {t(selecting ? 'cancelSelect' : 'select')}
          </button>
          {selecting && (<>
            <button type="button" className="chip" disabled={deleteBusy} onClick={() => setPicked(new Set(items.map((a) => a.id)))}>{t('selectAllShown')}</button>
            <button type="button" className="chip danger" disabled={deleteBusy || !picked.size} onClick={askDelete}>{t('deleteCount', { count: picked.size })}</button>
          </>)}
          {deleteError && <div className="error" role="alert">{deleteError}</div>}
        </div>
        <label className="size-ctl">
          <span>{t('size')}</span>
          <input type="range" min={120} max={480} step={20} value={size} aria-label={t('cardSize')}
            onChange={(e) => { const v = Number(e.target.value); setSize(v); localStorage.setItem('cardSize', String(v)) }} />
        </label>
      </div>
      {!items.length && !upcoming.length && !loading && (<p className="hint empty">{t(flatMode ? 'noMatches' : 'galleryEmpty')}</p>)}
      {sections.map((s) => (
        <section key={s.key} className="day">
          <h2 title={s.full}>{s.label}</h2>
          <div className="gallery">
            {placeholders(s.key).map((j) => <PlaceholderTile key={j.id} job={j} pct={pct[j.id] ?? j.progress} onOpen={onOpenJob} />)}
            {s.tiles.map((a) => <Tile key={a.id} a={a} onOpen={onOpen} onOpenJob={onOpenJob} selecting={selecting} picked={picked.has(a.id)} onToggle={toggle} previewAll={previewAll} jobs={jobs} pct={pct} />)}
          </div>
        </section>
      ))}
      {confirm && (
        <BulkDeleteModal ids={confirm.ids} plan={confirm.plan} onConfirm={doDelete} onCancel={() => setConfirm(null)} />
      )}
      {hasMore && (
        <div ref={sentinel} className="more">
          <button type="button" className="ghost" disabled={loading} onClick={onMore}>{t(loading ? 'loading' : 'loadMore')}</button>
        </div>
      )}
    </div>
  )
}
