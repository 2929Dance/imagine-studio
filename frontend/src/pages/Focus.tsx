import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, Check, Circle, Download, Play, Shuffle, Sparkles, Target, ThumbsDown, ThumbsUp, Trash2 } from 'lucide-react'
import { api, defaultRequest, downloadUrl, fileUrl, thumbUrl } from '../lib/api'
import type { Asset, AssetNode, Capabilities, DeleteResult, Job, JobCreate, Kind } from '../lib/api'
import { AssetInfo } from '../components/AssetInfo'
import { JobCard } from '../components/JobCard'
import { ConfirmModal } from '../components/ConfirmModal'
import { BulkDeleteModal } from '../components/BulkDeleteModal'
import { TagEditor } from '../components/TagEditor'
import { aspectFromFrame, countDescendants, flattenTree, frameFor, jobPrompt, promptWithMentions, sourceFor, videoLabel } from '../lib/presets'
import { PromptBar } from '../components/PromptBar'
import { PromptPanel } from '../components/PromptPanel'
import { ZoomImage } from '../components/ZoomImage'
import { useDismissed } from '../hooks/useDismissed'
import { useAwaitingResults } from '../hooks/useAwaitingResults'
import { useI18n } from '../i18n/I18nProvider'
import { statusLabel } from '../i18n/messages'
import type { Locale } from '../i18n/messages'

interface Props {
  rootId: string
  initialJob?: string | null
  tick: number
  caps: Capabilities | null
  jobs: Job[]
  onBack: () => void
  onJobsChanged: () => void
  onAssetsChanged: () => void | Promise<void>
  onDeleted: (id: string) => void
  onRated: (id: string, rating: -1 | 0 | 1) => void
  onTagFilter: (tag: string) => void
  onRemixToHome: (r: JobCreate) => void
}

type Sel = { type: 'asset' | 'job'; id: string }

const pendingLabel = (j: Job, locale: Locale) => j.status === 'failed' ? statusLabel(locale, 'failed')
  : j.status === 'done' ? null : `${statusLabel(locale, j.status === 'queued' ? 'queued' : j.stage)}…`

export function Focus({ rootId, initialJob, tick, caps, jobs, onBack, onJobsChanged, onAssetsChanged, onDeleted, onRated, onTagFilter, onRemixToHome }: Props) {
  const { locale, t } = useI18n()
  const [root, setRoot] = useState<AssetNode | null>(null)
  const [missing, setMissing] = useState(false)
  const removingRoot = useRef(false)
  const treeAnchor = useRef(rootId)
  const [sel, setSel] = useState<Sel>(initialJob ? { type: 'job', id: initialJob } : { type: 'asset', id: rootId })
  const [req, setReq] = useState<JobCreate>(() => defaultRequest('video'))
  const [promptOpen, setPromptOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [dismissed, dismiss] = useDismissed()
  const [confirmDelete, setConfirmDelete] = useState<Asset | null>(null)
  const [selecting, setSelecting] = useState(false)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [bulkConfirm, setBulkConfirm] = useState<{ ids: string[]; plan: DeleteResult } | null>(null)
  const [bulkBusy, setBulkBusy] = useState(false)
  const [bulkError, setBulkError] = useState<string | null>(null)
  const [ratings, setRatings] = useState<Record<string, -1 | 0 | 1>>({})
  const reportError = (e: unknown) => {
    setError(e instanceof Error ? e.message : String(e))
    setPromptOpen(true)
  }
  const ratingOf = (a: Asset) => ratings[a.id] ?? a.rating ?? 0
  const rate = async (a: Asset, r: -1 | 1) => {
    const next = ratingOf(a) === r ? 0 : r
    const previous = ratingOf(a)
    setRatings((m) => ({ ...m, [a.id]: next }))
    onRated(a.id, next)
    try {
      await api.rate(a.id, next)
      onAssetsChanged()
    } catch (e) {
      setRatings((m) => { const { [a.id]: _, ...rest } = m; return rest })
      onRated(a.id, previous)
      reportError(e)
    }
  }
  const [showPost, setShowPost] = useState(false)
  const [postUp, setPostUp] = useState(2)
  const [postFps, setPostFps] = useState(3)

  useEffect(() => {
    let stale = false
    api.tree(treeAnchor.current).then((t) => { if (!stale) { treeAnchor.current = t.id; setRoot(t) } })
      .catch(() => { if (!stale && !removingRoot.current) setMissing(true) })
    return () => { stale = true }
  }, [rootId, tick])

  const rows = useMemo(() => (root ? flattenTree(root) : []), [root])
  const ids = useMemo(() => new Set(rows.map((r) => r.node.id)), [rows])

  // once a followed job finishes, show its result (as soon as the tree contains it)
  const followed = sel.type === 'job' ? jobs.find((j) => j.id === sel.id) ?? null : null
  const result = followed?.status === 'done' ? followed.renders.flatMap((r) => r.asset_ids).find((id) => ids.has(id)) : undefined
  const cur: Sel = result ? { type: 'asset', id: result } : sel

  const selected = cur.type === 'asset' ? rows.find((r) => r.node.id === cur.id)?.node ?? null : null

  // keep the address in step with the selection without remounting (replaceState fires no hashchange)
  useEffect(() => {
    const h = cur.type === 'asset' ? `#/a/${cur.id}` : `#/a/${rootId}?j=${cur.id}`
    if (window.location.hash !== h) window.history.replaceState(null, '', h)
  }, [cur.type, cur.id, rootId])
  const source = root ? sourceFor(root, cur.type === 'asset' ? cur.id : null) : null
  const frame = root ? frameFor(root, source?.id ?? null) : null
  // default video/image aspect to the first frame's shape (walk past edits that may store a stale request aspect)
  const assetById = useMemo(() => {
    const map = new Map(rows.map((r) => [r.node.id, r.node as Asset]))
    return (id: string) => map.get(id) ?? null
  }, [rows])
  const frameAspect = aspectFromFrame(frame ?? source, assetById)
  useEffect(() => {
    if (!frameAspect || !caps?.aspect_ratios.includes(frameAspect)) return
    setReq((r) => {
      const videoOk = r.video.aspect_ratio === frameAspect
      const imageOk = r.image.aspect_ratio === frameAspect
      if (videoOk && imageOk) return r
      return {
        ...r,
        video: videoOk ? r.video : { ...r.video, aspect_ratio: frameAspect },
        image: imageOk ? r.image : { ...r.image, aspect_ratio: frameAspect },
      }
    })
  }, [frameAspect, caps])
  // Images and root videos (poster as the frame) can be edited; derived videos still edit via their image ancestor.
  const canEdit = source?.kind === 'image' || source?.kind === 'video'
  const mode: Kind = canEdit && req.kind === 'edit' ? 'edit' : 'video'

  // jobs that animate/derive from something in this tree; a finished one stays until its result is in the tree
  const awaiting = useAwaitingResults(jobs, ids)
  const pending = jobs
    .filter((j) => { const s = j.request.post_of ?? j.request.source_asset_id; return s && ids.has(s) })
    .filter((j) => j.status === 'queued' || j.status === 'running' || awaiting.has(j.id) || (j.status === 'failed' && !dismissed.has(j.id)))
    .sort((a, b) => a.created_at.localeCompare(b.created_at))

  // the left panel lists the tree with each pending job where its result will appear: under the image it derives from
  // (a video's results hang off its first frame, so a job on a video goes under that frame's image)
  const listing = useMemo(() => {
    const parentOf = (i: number) => { for (let k = i - 1; k >= 0; k--) if (rows[k].depth < rows[i].depth) return k; return -1 }
    const after = new Map<number, { job: Job; depth: number }[]>()  // row index to insert before (rows.length = the end)
    for (const job of pending) {
      let a = rows.findIndex((r) => r.node.id === (job.request.post_of ?? job.request.source_asset_id))
      while (a >= 0 && rows[a].node.kind === 'video') a = parentOf(a)
      let end = rows.length
      if (a >= 0) { end = a + 1; while (end < rows.length && rows[end].depth > rows[a].depth) end++ }
      after.set(end, [...(after.get(end) ?? []), { job, depth: a >= 0 ? rows[a].depth + 1 : 0 }])
    }
    const out: ({ row: (typeof rows)[number] } | { job: Job; depth: number })[] = []
    for (let k = 0; k <= rows.length; k++) {
      out.push(...(after.get(k) ?? []))
      if (k < rows.length) out.push({ row: rows[k] })
    }
    return out
  }, [rows, pending])
  const selJob = cur.type === 'job' ? followed : null
  const jobSrc = selJob ? selJob.request.post_of ?? selJob.request.source_asset_id : null
  const jobFrame = root && jobSrc ? frameFor(root, jobSrc)?.id : undefined

  const postprocess = async (a: Asset) => {
    setError(null)
    try {
      const job = await api.postprocess(a.id, postUp, postFps)
      setShowPost(false)
      onJobsChanged()
      setSel({ type: 'job', id: job.id })
    } catch (e) {
      reportError(e)
    }
  }

  const submit = async (r: JobCreate = req, follow = true) => {
    const anchor = frame ?? source
    if (!anchor) return
    setBusy(true)
    setError(null)
    try {
      const job = await api.createJob({ ...r, kind: mode, source_asset_id: anchor.id })
      setReq({ ...req, reuse_enhanced_prompt: null, parent_id: null })
      onJobsChanged()
      if (follow) setSel({ type: 'job', id: job.id })
    } catch (e) {
      reportError(e)
    } finally {
      setBusy(false)
    }
  }

  const remix = async (a: Asset, reusePrompt: boolean) => {
    try {
      const r = await api.remix(a.id, reusePrompt)
      if (r.source_asset_id && ids.has(r.source_asset_id)) {
        setSel({ type: 'asset', id: r.source_asset_id })
        setReq(r)
        setPromptOpen(true)
        setError(null)
      } else {
        onRemixToHome(r)
      }
    } catch (e) {
      reportError(e)
    }
  }

  const remove = async (a: Asset) => {
    setConfirmDelete(null)
    // deleting the root makes the tree refetch (triggered by the refresh events) 404, which must not show "Not found"
    if (a.id === root?.id) removingRoot.current = true
    try {
      await api.deleteAsset(a.id)
    } catch (e) {
      removingRoot.current = false
      reportError(e)
      return
    }
    onDeleted(a.id)
    if (a.id === root?.id) {
      await Promise.resolve(onAssetsChanged()).catch(() => {})
      onBack()
    } else {
      setSel({ type: 'asset', id: root?.id ?? rootId })
      onAssetsChanged()
    }
  }
  const deleting = confirmDelete ? rows.find((r) => r.node.id === confirmDelete.id)?.node : undefined
  const derivedCount = deleting && deleting.kind !== 'video' ? countDescendants(deleting) : 0
  const stopSelecting = () => { setSelecting(false); setPicked(new Set()); setBulkError(null) }
  const togglePicked = (id: string) => setPicked((current) => {
    const next = new Set(current)
    if (next.has(id)) next.delete(id); else next.add(id)
    return next
  })
  const askBulkDelete = async () => {
    const ids = [...picked].filter((id) => rows.some((r) => r.node.id === id))
    if (!ids.length || bulkBusy) return
    setBulkBusy(true)
    setBulkError(null)
    try {
      setBulkConfirm({ ids, plan: await api.deleteMany(ids, true) })
    } catch (e) {
      setBulkError((e as Error).message)
    } finally {
      setBulkBusy(false)
    }
  }
  const removePicked = async () => {
    if (!bulkConfirm || !root || bulkBusy) return
    const selectedIds = bulkConfirm.ids
    const deletesRoot = selectedIds.includes(root.id)
    setBulkConfirm(null)
    setBulkBusy(true)
    setBulkError(null)
    if (deletesRoot) removingRoot.current = true
    try {
      await api.deleteMany(selectedIds, false, bulkConfirm.plan.liked_ids)
    } catch (e) {
      removingRoot.current = false
      setBulkError((e as Error).message)
      setBulkBusy(false)
      return
    }
    selectedIds.forEach(onDeleted)
    stopSelecting()
    if (deletesRoot) {
      onBack()
      try { await onAssetsChanged() } catch (e) { setBulkError((e as Error).message) }
    } else {
      try {
        const updated = await api.tree(root.id)
        setRoot(updated)
        if (cur.type === 'asset' && !flattenTree(updated).some((r) => r.node.id === cur.id)) {
          setSel({ type: 'asset', id: updated.id })
        }
        await onAssetsChanged()
      } catch (e) {
        setBulkError((e as Error).message)
      }
    }
    setBulkBusy(false)
  }

  if (missing) return <div className="focus-empty"><button onClick={onBack}><ArrowLeft aria-hidden="true" /> {t('back')}</button><p className="hint">{t('notFound')}</p></div>
  if (!root) return <div className="focus-empty hint">{t('loading')}</div>

  return (
    <div className="focus">
      <div className="focus-body">
        <nav className="derived">
          <button className="ghost back" onClick={onBack}><ArrowLeft aria-hidden="true" /> {t('all')}</button>
          <div className="focus-select">
            <button type="button" className={`chip ${selecting ? 'open' : ''}`} disabled={bulkBusy}
              onClick={() => selecting ? stopSelecting() : setSelecting(true)}>
              {t(selecting ? 'cancelSelect' : 'select')}
            </button>
            {selecting && <>
              <button type="button" className="chip" disabled={bulkBusy} onClick={() => setPicked(new Set(rows.map((r) => r.node.id)))}>{t('selectAll')}</button>
              <button type="button" className="chip danger" disabled={bulkBusy || !picked.size} onClick={askBulkDelete}>{t('deleteCount', { count: picked.size })}</button>
            </>}
            {bulkError && <div className="error" role="alert">{bulkError}</div>}
          </div>
          {listing.map((item) => 'row' in item ? (
            <button key={item.row.node.id} className={`row ${ratingOf(item.row.node) ? 'row-rated' : ''} ${selecting ? picked.has(item.row.node.id) ? 'picked' : '' : cur.type === 'asset' && cur.id === item.row.node.id ? 'on' : ''}`}
              style={{ marginLeft: item.row.depth * 14 }} disabled={bulkBusy} aria-pressed={selecting ? picked.has(item.row.node.id) : undefined}
              onClick={() => selecting ? togglePicked(item.row.node.id) : setSel({ type: 'asset', id: item.row.node.id })}>
              {selecting && <span className="select-indicator" aria-hidden="true">{picked.has(item.row.node.id) ? <Check /> : <Circle />}</span>}
              <img src={thumbUrl(item.row.node.id)} alt="" />
              <span className="row-text">
                <b>{item.row.node.kind === 'video' && <><Play aria-hidden="true" /> </>}{item.row.node.kind === 'video' ? videoLabel(item.row.node.params, locale) : t(item.row.depth === 0 ? 'original' : item.row.node.params.op === 'edit' ? 'edit' : 'image')}</b>
                <small>{promptWithMentions(item.row.node.user_prompt, item.row.node.params.refmods)}</small>
              </span>
              {ratingOf(item.row.node) !== 0 && (
                <span className="row-rating" role="img" aria-label={t(ratingOf(item.row.node) === 1 ? 'liked' : 'disliked')}>
                  {ratingOf(item.row.node) === 1 ? <ThumbsUp aria-hidden="true" /> : <ThumbsDown aria-hidden="true" />}
                </span>
              )}
            </button>
          ) : (
            <button key={item.job.id} className={`row pending ${cur.type === 'job' && cur.id === item.job.id ? 'on' : ''}`}
              style={{ marginLeft: item.depth * 14 }} disabled={selecting} title={selecting ? t('onlyFinished') : undefined}
              onClick={() => setSel({ type: 'job', id: item.job.id })}>
              <div className="ph">{item.job.status === 'failed' ? '!' : '…'}</div>
              <span><b>{pendingLabel(item.job, locale) ?? t('finishing')}</b><small>{jobPrompt(item.job)}</small></span>
            </button>
          ))}
        </nav>

        <section className="stage-pane">
          {selected && (
            <>
              <div className="viewer">
                {selected.kind === 'video'
                  ? <video key={selected.id} src={fileUrl(selected.id)} poster={thumbUrl(selected.id)} controls autoPlay loop playsInline />
                  : <ZoomImage key={selected.id} src={fileUrl(selected.id)} alt={selected.user_prompt} />}
              </div>
            </>
          )}
          {selJob && (
            <>
              <JobCard job={selJob} frameId={jobFrame} onFinished={onJobsChanged} part="media" />
              {selJob.status === 'failed' && (
                <button className="ghost" onClick={() => { dismiss(selJob.id); setSel({ type: 'asset', id: root?.id ?? rootId }) }}>{t('dismiss')}</button>
              )}
            </>
          )}
        </section>

        <aside className="side" inert={selecting} aria-disabled={selecting}>
          {selJob && <JobCard key={selJob.id} job={selJob} onFinished={() => {}} part="info" caps={caps} />}
          {selected && (
            <>
              <AssetInfo a={selected} caps={caps} />
              <TagEditor key={selected.id} id={selected.id} initial={selected.tags ?? []} onChanged={onAssetsChanged} onPick={onTagFilter} />
              <div className="asset-actions">
                <div className="asset-toolbar">
                  <div className="asset-ratings" role="group" aria-label={t('rating')}>
                    <button className={ratingOf(selected) === 1 ? 'on' : ''} title={t('like')} aria-label={t('like')} aria-pressed={ratingOf(selected) === 1} onClick={() => rate(selected, 1)}><ThumbsUp aria-hidden="true" /></button>
                    <button className={ratingOf(selected) === -1 ? 'on' : ''} title={t('dislike')} aria-label={t('dislike')} aria-pressed={ratingOf(selected) === -1} onClick={() => rate(selected, -1)}><ThumbsDown aria-hidden="true" /></button>
                  </div>
                  <div className="asset-file-actions">
                    <a className="btn" href={downloadUrl(selected.id)} download><Download aria-hidden="true" /> {t('download')}</a>
                    <button className="danger" onClick={() => setConfirmDelete(selected)}><Trash2 aria-hidden="true" /> {t('delete')}</button>
                  </div>
                </div>
                <div className="asset-recipes" role="group" aria-label={t('createFromThis')}>
                  <span className="asset-actions-label">{t('createFromThis')}</span>
                  <button onClick={() => remix(selected, false)}
                    title={t('newVariationHelp')}><Shuffle aria-hidden="true" /> {t('newVariation')}</button>
                  <button onClick={() => remix(selected, true)}
                    title={t('reusePromptHelp')}><Target aria-hidden="true" /> {t('reusePrompt')}</button>
                  {selected.kind === 'video' && (
                    <div className="post-wrap">
                      <button className={showPost ? 'on' : ''} onClick={() => setShowPost(!showPost)}
                        title={t('upscaleFpsHelp')}><Sparkles aria-hidden="true" /> {t('upscaleFps')}</button>
                      {showPost && (
                        <div className="popover postbox">
                          <label>{t('resolution')}
                            <select value={postUp} onChange={(e) => setPostUp(+e.target.value)}>
                              <option value={1}>{t('keep')}</option><option value={1.5}>{new Intl.NumberFormat(locale).format(1.5)}x (RTX VSR)</option><option value={2}>2x (RTX VSR)</option>
                            </select>
                          </label>
                          <label>{t('frameRate')}
                            <select value={postFps} onChange={(e) => setPostFps(+e.target.value)}>
                              {[1, 2, 3, 4].map((m) => <option key={m} value={m}>{m === 1 ? t('keep') : `${m}x (RIFE)`}</option>)}
                            </select>
                          </label>
                          <button disabled={postUp === 1 && postFps === 1} onClick={() => postprocess(selected)}>{t('run')}</button>
                          <small className="hint">{t('newVideoHelp')}</small>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </aside>
      </div>

      <PromptPanel open={promptOpen} onToggle={() => setPromptOpen((v) => !v)}>
        {source ? (
          <PromptBar req={{ ...req, kind: mode }} setReq={setReq} caps={caps} source={source} frameId={frame?.id}
            kinds={canEdit ? ['video', 'edit'] : ['video']}
            onSubmit={submit} busy={busy} error={error} />
        ) : (
          <div className="promptbar hint">{t('noVideoFrame')}</div>
        )}
      </PromptPanel>
      {confirmDelete && (
        <ConfirmModal title={t('deleteItemTitle')} confirmLabel={t('delete')} danger
          onConfirm={() => remove(confirmDelete)} onCancel={() => setConfirmDelete(null)}>
          {derivedCount > 0 ? t('deleteDerived', { count: derivedCount }) : t('irreversible')}
        </ConfirmModal>
      )}
      {bulkConfirm && (
        <BulkDeleteModal ids={bulkConfirm.ids} plan={bulkConfirm.plan} onConfirm={removePicked} onCancel={() => setBulkConfirm(null)} />
      )}
    </div>
  )
}
