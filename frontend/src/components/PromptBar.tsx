import { useLayoutEffect, useRef, useState } from 'react'
import { refmodThumb, thumbUrl } from '../lib/api'
import type { Asset, Capabilities, H3Params, JobCreate, Kind, ModelOption, RefmodRef } from '../lib/api'
import { useChoices } from '../hooks/useChoices'
import { dimensions, extractMentions, IMAGE_RES, refmodLabel, refmodMentions, shortAspect, VIDEO_RES } from '../lib/presets'
import { Menu, Options, Toggle } from './PromptMenus'

const KIND_LABEL: Record<Kind, string> = { image: 'Image', video: 'Video', edit: 'Edit' }

const asOptions = (list: ModelOption[]) => list.map((o) => ({ value: o.id, label: o.label, disabled: !o.available, title: o.available ? o.note : o.reason ?? undefined }))
/** Label of the chosen option; a choice that cannot be used right now is flagged. */
const shown = (list: ModelOption[], id?: string | null) => {
  const o = list.find((x) => x.id === id)
  return o ? `${o.label}${o.available ? '' : ' ⚠'}` : id ?? '…'
}

interface Props {
  req: JobCreate
  setReq: (r: JobCreate) => void
  caps: Capabilities | null
  /** Image the video starts from. Null = text-to-video / new image. */
  source: Asset | null
  /** Asset whose picture is shown as the first frame, when it differs from `source`. */
  frameId?: string
  /** Kinds the user may switch between; a single kind hides the switch. */
  kinds: Kind[]
  onClearSource?: () => void
  onSubmit: (req: JobCreate, follow?: boolean) => void | Promise<void>
  busy: boolean
  error: string | null
}

export function PromptBar({ req, setReq, caps, source, frameId, kinds, onClearSource, onSubmit, busy, error }: Props) {
  const isVideo = req.kind === 'video'
  const isEdit = req.kind === 'edit'
  const params = isVideo ? req.video : req.image
  const set = (patch: Partial<JobCreate>) => setReq({ ...req, ...patch })
  const setParams = (patch: Record<string, unknown>) =>
    setReq(isVideo ? { ...req, video: { ...req.video, ...patch } } : { ...req, image: { ...req.image, ...patch } })
  const setH3 = (patch: Partial<H3Params>) => setReq({ ...req, h3: { ...req.h3, ...patch } })

  const maxMp = caps?.video_max_megapixels ?? 0.4
  const maxDur = caps?.video_max_duration ?? 6
  const presets = isVideo ? VIDEO_RES : IMAGE_RES
  const preset = presets.find((p) => Math.abs(p.mp - params.megapixels) < 0.005)
  const tooBig = (mp: number) => isVideo && mp > maxMp + 1e-6

  // the model for this request: its own (a remix keeps what the asset was made with), else the last one picked, else the server's default
  const [choices, remember] = useChoices()
  const h3Model = req.h3.model ?? choices.h3_model ?? caps?.h3_model
  const h3Sampler = req.h3.sampler ?? choices.h3_sampler ?? caps?.h3_sampler
  // "@name" selects a refmod for video, editing, or a new H3 Still image.
  const isNewImage = req.kind === 'image'
  const h3Edit = isEdit
  const mentions = isVideo || isNewImage || h3Edit ? extractMentions(req.prompt, caps?.refmods.map((m) => m.name) ?? []) : null
  const names = [...new Set([...req.h3.refmods.map((r) => r.name), ...(mentions?.refmods ?? [])])]
  const refmods: RefmodRef[] = names.map((name) =>
    req.h3.refmods.find((r) => r.name === name) ?? { name, strength: 1 })
  const maxRefmods = caps?.max_refmods ?? 8
  const tooManyRefs = refmods.length > maxRefmods
  const text = mentions ? mentions.prompt : req.prompt.trim()
  const canSubmit = (text.length > 0 || (!isEdit && !(isNewImage && refmods.length))) && !busy && !tooManyRefs
  const [queue, setQueue] = useState(1)
  const [sending, setSending] = useState(false)

  const hasRef = isNewImage && refmods.length > 0
  const imageModel = req.image.model ?? choices.image_model ?? caps?.image_model ?? 'moss'
  const activeImageModel = hasRef ? 'h3still' : imageModel
  const h3still = h3Edit || (isNewImage && activeImageModel === 'h3still')
  const updateRefmod = (name: string, patch: Partial<RefmodRef>) =>
    setH3({ refmods: refmods.map((r) => ({
      ...r, ...(!isVideo ? { copies: r.copies ?? choices.ref_copies ?? 1 } : {}), ...(r.name === name ? patch : {}),
    })) })
  const withChoices = (r: JobCreate): JobCreate =>
    ({ ...r, image: { ...r.image, model: r.kind === 'image' ? (r.h3.refmods.length ? 'h3still' : imageModel) : r.image.model },
      h3: { ...r.h3, model: h3Model ?? null, sampler: h3Sampler ?? null } })

  const taRef = useRef<HTMLTextAreaElement>(null)
  const highlightsRef = useRef<HTMLDivElement>(null)
  const [hoveredRef, setHoveredRef] = useState<{ name: string; left: number } | null>(null)
  const [taHeight, setTaHeight] = useState<number | null>(null)
  useLayoutEffect(() => {
    const ta = taRef.current, highlights = highlightsRef.current
    if (!ta || !highlights) return
    const sync = () => {
      highlights.style.width = `${ta.clientWidth}px`
      highlights.style.height = `${ta.clientHeight}px`
      highlights.scrollTop = ta.scrollTop
      highlights.scrollLeft = ta.scrollLeft
    }
    sync()
    const observer = new ResizeObserver(sync)
    observer.observe(ta)
    return () => observer.disconnect()
  }, [req.prompt, taHeight])
  const mentionRanges = refmodMentions(req.prompt, caps?.refmods.map((m) => m.name) ?? [])
  const highlighted = mentionRanges.map((range, i) => (
    <span key={range.start}>{req.prompt.slice(i ? mentionRanges[i - 1].end : 0, range.start)}
      <mark data-refmod={range.name}>{req.prompt.slice(range.start, range.end)}</mark>
    </span>
  ))
  const startResize = (e: React.PointerEvent<HTMLDivElement>) => {
    const ta = taRef.current
    if (!ta) return
    e.currentTarget.setPointerCapture(e.pointerId)
    const y0 = e.clientY, h0 = ta.offsetHeight
    const move = (ev: PointerEvent) => setTaHeight(Math.min(window.innerHeight * 0.6, Math.max(56, h0 + y0 - ev.clientY)))
    const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up) }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }
  const [mention, setMention] = useState<{ start: number; query: string } | null>(null)
  const [hi, setHi] = useState(0)
  const matches = mention && (isVideo || isNewImage || h3Edit)
    ? (caps?.refmods ?? []).filter((m) => refmodLabel(m.name).toLowerCase().startsWith(mention.query.toLowerCase()))
    : []
  const picking = matches.length > 0

  const detect = (value: string, caret: number) => {
    const m = /(^|\s)@([\w-]*)$/.exec(value.slice(0, caret))
    setMention(m ? { start: caret - m[2].length - 1, query: m[2] } : null)
    setHi(0)
  }
  const pick = (name: string) => {
    const ta = taRef.current
    if (!mention || !ta) return
    const insert = `@${refmodLabel(name)} `
    const pos = mention.start + insert.length
    set({ prompt: req.prompt.slice(0, mention.start) + insert + req.prompt.slice(ta.selectionStart) })
    setMention(null)
    requestAnimationFrame(() => { ta.focus(); ta.setSelectionRange(pos, pos) })
  }

  const buildReq = (): JobCreate => {
    const selected = refmods.map((r) => ({ ...r, ...(isNewImage ? { strength: 1 } : {}),
      ...(!isVideo ? { copies: r.copies ?? choices.ref_copies ?? 1 } : {}) }))
    return { ...req, h3: { ...req.h3, refmods: selected } }
  }

  // Queue N separate jobs one after another; each gets its own prompt enhancement and seed
  const submit = async () => {
    if (!canSubmit || sending) return
    const base = withChoices(buildReq())
    setSending(true)
    try {
      for (let i = 0; i < queue; i++) {
        const seed = base[isVideo ? 'video' : 'image'].seed
        const next = seed == null || i === 0 ? base
          : isVideo ? { ...base, video: { ...base.video, seed: seed + i } } : { ...base, image: { ...base.image, seed: seed + i } }
        await onSubmit(next, i === 0) // only the first job is opened; the rest just queue behind it
      }
    } finally {
      setSending(false)
    }
  }

  return (
    <form className="promptbar" onSubmit={(e) => { e.preventDefault(); submit() }}>
      <div className="resize-grip" title="Drag to resize · double-click to reset" onPointerDown={startResize}
        onDoubleClick={() => setTaHeight(null)} />
      {error && <div className="error">{error}</div>}
      {tooManyRefs && <div className="error">Select at most {maxRefmods} characters. Remove extra mentions or selections.</div>}
      {req.reuse_enhanced_prompt && (
        <div className="reuse">
          Re-rendering the exact earlier prompt (no LLM).
          <button type="button" className="ghost" onClick={() => set({ reuse_enhanced_prompt: null })}>Re-enhance</button>
        </div>
      )}
      <div className="input-row">
        {(isVideo || isEdit) && source && (
          <div className="frame" title={isEdit ? 'Image to edit' : 'First frame (I2VA)'}>
            <img src={thumbUrl(frameId ?? source.id)} alt="first frame" />
            {onClearSource && <button type="button" className="x" onClick={onClearSource}>✕</button>}
          </div>
        )}
        <div className="ta">
          {picking && (
            <div className="popover mention">
              {matches.map((m, i) => (
                <button type="button" key={m.name} className={i === hi ? 'on' : ''}
                  onMouseDown={(e) => { e.preventDefault(); pick(m.name) }} onMouseEnter={() => setHi(i)}>
                  <span className="ref">
                    {m.has_thumbnail && <img src={refmodThumb(m.name)} alt="" />}@{refmodLabel(m.name)}
                  </span>
                </button>
              ))}
            </div>
          )}
          <div className="mention-highlights" ref={highlightsRef} aria-hidden="true">
            {highlighted}{req.prompt.slice(mentionRanges.length ? mentionRanges[mentionRanges.length - 1].end : 0)}{' '}
          </div>
          {hoveredRef && !picking && (
            <div className="mention-preview" style={{ left: hoveredRef.left }} aria-hidden="true">
              <img src={refmodThumb(hoveredRef.name)} alt="" />
              <span>{refmodLabel(hoveredRef.name)}</span>
            </div>
          )}
          <textarea
            ref={taRef}
            rows={4}
            style={taHeight ? { height: taHeight } : undefined}
            placeholder={isEdit ? 'Describe the change… (@ to choose a character)'
              : isVideo ? (source ? 'Describe the motion… (@ to choose a character)' : 'Describe the video… (@ to choose a character)')
              : 'Describe the image… (@ to choose a character)'}
            value={req.prompt}
            onScroll={(e) => {
              setHoveredRef(null)
              if (highlightsRef.current) {
                highlightsRef.current.scrollTop = e.currentTarget.scrollTop
                highlightsRef.current.scrollLeft = e.currentTarget.scrollLeft
              }
            }}
            onChange={(e) => {
              setHoveredRef(null)
              const prompt = e.target.value
              const nextMentions = extractMentions(prompt, caps?.refmods.map((m) => m.name) ?? []).refmods
              const removed = (mentions?.refmods ?? []).filter((name) => !nextMentions.includes(name))
              setReq({ ...req, prompt, h3: { ...req.h3, refmods: req.h3.refmods.filter((r) => !removed.includes(r.name)) } })
              detect(prompt, e.target.selectionStart)
            }}
            onMouseMove={(e) => {
              const area = e.currentTarget.getBoundingClientRect()
              for (const mark of highlightsRef.current?.querySelectorAll('mark[data-refmod]') ?? []) {
                const name = mark.getAttribute('data-refmod')
                if (!name || !caps?.refmods.some((r) => r.name === name && r.has_thumbnail)) continue
                for (const rect of mark.getClientRects()) {
                  if (e.clientX >= rect.left && e.clientX <= rect.right && e.clientY >= rect.top && e.clientY <= rect.bottom) {
                    const left = Math.max(0, Math.min(rect.left - area.left, area.width - 168))
                    setHoveredRef((prev) => prev?.name === name && prev.left === left ? prev : { name, left })
                    return
                  }
                }
              }
              setHoveredRef(null)
            }}
            onMouseLeave={() => setHoveredRef(null)}
            onBlur={() => setMention(null)}
            onKeyDown={(e) => {
              if (picking) {
                if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                  e.preventDefault()
                  setHi((hi + (e.key === 'ArrowDown' ? 1 : matches.length - 1)) % matches.length)
                  return
                }
                if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); pick(matches[hi].name); return }
                if (e.key === 'Escape') { e.preventDefault(); setMention(null); return }
              }
              if (e.key === 'Enter' && !e.shiftKey && canSubmit) { e.preventDefault(); submit() }
            }}
          />
        </div>
        <div className="go">
          <button className="primary" disabled={!canSubmit || sending}>{busy || sending ? '…' : queue > 1 ? `Generate ×${queue}` : 'Generate'}</button>
          <Menu label="Queue" display={`×${queue}`} value={queue} onChange={setQueue}
            options={[1, 2, 3, 4, 6, 8].map((v) => ({ value: v, label: v === 1 ? 'Just one' : `${v} jobs`, title: v === 1 ? undefined : `Queue ${v} separate jobs, each with its own prompt and seed` }))} />
        </div>
      </div>

      <div className="chips">
        {kinds.length > 1 && (
          <div className="seg" role="group" aria-label="Mode">
            {kinds.map((k) => (
              <button type="button" key={k} className={k === req.kind ? 'on' : ''}
                onClick={() => set({ kind: k })}>{KIND_LABEL[k]}</button>
            ))}
          </div>
        )}
        {!isEdit && (
          <Menu label="Aspect" display={shortAspect(params.aspect_ratio)} value={params.aspect_ratio}
            onChange={(v) => setParams({ aspect_ratio: v })}
            options={(caps?.aspect_ratios ?? [params.aspect_ratio]).map((a) => ({ value: a, label: a }))} />
        )}
        <Menu label="Res" value={params.megapixels} onChange={(v) => setParams({ megapixels: v })}
          display={preset?.label ?? `${params.megapixels} MP`}
          options={presets.map((p) => ({
            value: p.mp,
            label: <>{p.label} <small>{dimensions(params.aspect_ratio, p.mp)}</small></>,
            disabled: tooBig(p.mp),
            title: tooBig(p.mp) ? `Above the server limit of ${maxMp} MP (IMAGINE_VIDEO_MAX_MEGAPIXELS)` : `${p.mp} MP`,
          }))} />
        {isNewImage && caps && (caps.image_models?.length ?? 0) > 0 && (
          <Menu label="Image model" display={shown(caps.image_models, activeImageModel)} value={activeImageModel}
            onChange={(v) => { if (v === 'moss' || v === 'h3still') { setParams({ model: v }); remember({ image_model: v }) } }}
            options={asOptions(caps.image_models).map((o) => hasRef && o.value === 'moss'
              ? { ...o, disabled: true, title: 'Character references require H3 Still' } : o)} />
        )}
        {isVideo ? (
          <>
            <Menu label="Length" display={`${req.video.duration}s`} value={req.video.duration}
              onChange={(v) => setParams({ duration: v })} options={[]}>
              <label className="strength solo">
                {req.video.duration} seconds
                <input type="range" min={2} max={Math.max(2, Math.floor(maxDur))} step={1} value={req.video.duration}
                  onChange={(e) => setParams({ duration: +e.target.value })} />
              </label>
            </Menu>
          </>
        ) : null}
        {(caps?.refmods.length ?? 0) > 0 && (
          <Menu label="Character" value={refmods.length ? null : ''}
            display={refmods.length ? refmods.map((r) => refmodLabel(r.name)).join(', ') : 'None'}
            onChange={(name) => {
              const removed = !name ? names : names.includes(name) ? [name] : []
              setReq({
                ...req,
                prompt: removed.length ? extractMentions(req.prompt, removed).prompt : req.prompt,
                h3: { ...req.h3, refmods: !name ? [] : names.includes(name)
                  ? refmods.filter((r) => r.name !== name)
                  : [...refmods, { name, strength: 1, ...(!isVideo ? { copies: choices.ref_copies ?? 1 } : {}) }] },
              })
            }}
            options={[
              { value: '', label: 'None' },
              ...caps!.refmods.map((m) => ({
                value: m.name,
                disabled: !names.includes(m.name) && refmods.length >= maxRefmods,
                label: <span className="ref">{m.has_thumbnail && <><img src={refmodThumb(m.name)} alt="" /><img className="big" src={refmodThumb(m.name)} alt="" /></>}{names.includes(m.name) ? '✓ ' : ''}{refmodLabel(m.name)}</span>,
              })),
            ]}>
            {isVideo && refmods.map((refmod) => (
              <label className="strength" key={refmod.name}>
                {refmods.length > 1 ? `${refmodLabel(refmod.name)} strength` : 'Strength'} {refmod.strength}
                <input type="range" min={0} max={1} step={0.1} value={refmod.strength}
                  onChange={(e) => updateRefmod(refmod.name, { strength: +e.target.value })} />
              </label>
            ))}
          </Menu>
        )}
        <Options>
          <div className="chips">
            <span className="hint">Detail</span>
            {isVideo && (
              <>
                <Menu label="Quality" display={{ 6: 'Fast', 8: 'Balanced', 10: 'Detailed' }[req.h3.steps] ?? `${req.h3.steps} steps`}
                  value={req.h3.steps} onChange={(v) => { if (v === 6 || v === 8 || v === 10) setH3({ steps: v }) }}
                  options={[{ value: 6, label: 'Fast (6 steps)' }, { value: 8, label: 'Balanced (8 steps)' }, { value: 10, label: 'Detailed (10 steps)' }]} />
                <Menu label="Upscale" display={req.video.upscale > 1 ? `${req.video.upscale}x` : 'Off'} value={req.video.upscale}
                  onChange={(v) => setParams({ upscale: v })}
                  options={[{ value: 1, label: 'Off' }, { value: 1.5, label: '1.5x (RTX VSR)' }, { value: 2, label: '2x (RTX VSR)' }]} />
                <Menu label="FPS" display={`${24 * req.video.interpolate}`} value={req.video.interpolate}
                  onChange={(v) => setParams({ interpolate: v })}
                  options={[1, 2, 3, 4].map((m) => ({ value: m, label: m === 1 ? '24 fps (off)' : `${24 * m} fps (RIFE ${m}x)` }))} />
              </>
            )}
            <input className="seed" type="number" placeholder="seed" value={params.seed ?? ''}
              onChange={(e) => setParams({ seed: e.target.value === '' ? null : +e.target.value })} />
          </div>
          {!isEdit && (
            <div className="chips">
              <span className="hint">Enhancement</span>
              {isVideo && source && (
                <Toggle on={req.use_source_context} onChange={(v) => set({ use_source_context: v })}
                  title="Pass the image's prompt to the LLM so the video stays consistent. With an empty prompt it is used directly, without the LLM">Image context</Toggle>
              )}
              <Toggle on={req.enhance && !req.reuse_enhanced_prompt} disabled={!!req.reuse_enhanced_prompt}
                onChange={(v) => set({ enhance: v })} title="Rewrite the prompt with the local LLM">Enhance</Toggle>
              {req.enhance && !req.reuse_enhanced_prompt && (
                <Menu label="Variation" value={req.llm_temperature ?? null}
                  display={req.llm_temperature === 0.6 ? 'Consistent' : req.llm_temperature === 1.3 ? 'Creative' : 'Balanced'}
                  onChange={(v) => set({ llm_temperature: v })}
                  options={[{ value: 0.6, label: 'Consistent (0.6)' }, { value: null, label: 'Balanced (1.0)' }, { value: 1.3, label: 'Creative (1.3)' }]} />
              )}
            </div>
          )}
          {caps && (isVideo || h3still) && (
            <div className="chips">
              <span className="hint">Advanced</span>
              {(isVideo || h3still) && (
                <>
                  <Menu label="Model" display={shown(caps.h3_models, h3Model)} value={h3Model ?? ''}
                    onChange={(v) => { setH3({ model: v }); remember({ h3_model: v }) }} options={asOptions(caps.h3_models)} />
                  <Menu label="Sampler" display={shown(caps.h3_samplers, h3Sampler)} value={h3Sampler ?? ''}
                    onChange={(v) => { setH3({ sampler: v }); remember({ h3_sampler: v }) }} options={asOptions(caps.h3_samplers)} />
                </>
              )}
              {!isVideo && refmods.map((refmod) => {
                const refCopies = refmod.copies ?? choices.ref_copies ?? 1
                return <Menu key={refmod.name} label={refmods.length > 1 ? `${refmodLabel(refmod.name)} copies` : 'Copies'} display={refCopies} value={refCopies} onChange={() => {}} options={[]}>
                  <label className="strength solo" title="How many times the character is injected. More copies hold the face tighter (2–3 is the sweet spot) but cost time and VRAM. Strength itself tops out at 1">
                    {refCopies}
                    <input type="range" min={1} max={4} step={1} value={refCopies}
                      onChange={(e) => {
                        const v = +e.target.value
                        remember({ ref_copies: v })
                        updateRefmod(refmod.name, { copies: v })
                      }} />
                  </label>
                </Menu>
              })}
            </div>
          )}
        </Options>
      </div>
    </form>
  )
}
