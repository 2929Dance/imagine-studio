import { useRef, useState } from 'react'
import { refmodThumb, thumbUrl } from '../lib/api'
import type { Asset, Capabilities, JobCreate, Kind, ModelOption } from '../lib/api'
import { useChoices } from '../hooks/useChoices'
import { dimensions, extractMentions, IMAGE_RES, refmodLabel, shortAspect, VIDEO_RES } from '../lib/presets'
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
  const setH3 = (patch: Record<string, unknown>) => setReq({ ...req, video: { ...req.video, ...patch } })  // H3's own options, also for an H3 Still image

  const maxMp = caps?.video_max_megapixels ?? 0.4
  const maxDur = caps?.video_max_duration ?? 6
  const presets = isVideo ? VIDEO_RES : IMAGE_RES
  const preset = presets.find((p) => Math.abs(p.mp - params.megapixels) < 0.005)
  const refmod = req.video.refmods[0]
  const tooBig = (mp: number) => isVideo && mp > maxMp + 1e-6

  // the model for this request: its own (a remix keeps what the asset was made with), else the last one picked, else the server's default
  const [choices, remember] = useChoices()
  const h3Model = req.video.model ?? choices.h3_model ?? caps?.h3_model
  const h3Sampler = req.video.sampler ?? choices.h3_sampler ?? caps?.h3_sampler
  const editModel = req.image.edit_model ?? choices.edit_model ?? caps?.edit_model
  const refModel = req.image.ref_model ?? choices.ref_model ?? caps?.ref_model

  // "@name" selects that refmod: the character for a video (or an H3 Still edit), or the reference image (edit LoRA) for a new image
  const isNewImage = req.kind === 'image'
  const h3Edit = isEdit && editModel === 'h3still'
  const mentions = isVideo || isNewImage || h3Edit ? extractMentions(req.prompt, caps?.refmods.map((m) => m.name) ?? []) : null
  const text = mentions ? mentions.prompt : req.prompt.trim()
  const canSubmit = (text.length > 0 || (!isEdit && !(isNewImage && mentions?.refmods.length))) && !busy
  const [queue, setQueue] = useState(1)
  const [sending, setSending] = useState(false)

  const hasRef = isNewImage && !!mentions?.refmods.length  // a new image with a character: how it is read from the icon
  const refStrength = req.image.ref_strength ?? choices.ref_strength ?? 1
  const refFidelity = req.image.ref_fidelity ?? choices.ref_fidelity ?? 1
  const snapref = hasRef && refModel === 'snapref'
  const h3still = (hasRef && refModel === 'h3still') || h3Edit  // H3 renders the image, so it takes H3's checkpoint and sampler
  // how many times the refmod is injected: an edit carries it on its refmod, a new image with a character on the image params
  const refCopies = (h3Edit ? req.video.refmods[0]?.copies : req.image.ref_copies) ?? choices.ref_copies ?? 1
  const withChoices = (r: JobCreate): JobCreate =>
    r.kind === 'video' ? { ...r, video: { ...r.video, model: h3Model ?? null, sampler: h3Sampler ?? null } }
      : r.kind === 'edit' ? { ...r, image: { ...r.image, edit_model: editModel ?? null },
          ...(editModel === 'h3still' ? { video: { ...r.video, model: h3Model ?? null, sampler: h3Sampler ?? null } } : {}) }
      : r.reference_refmod ? { ...r, image: { ...r.image, ref_model: refModel ?? null,
          ...(refModel === 'snapref' ? { ref_strength: refStrength, ref_fidelity: refFidelity } : {}),
          ...(refModel === 'h3still' ? { ref_copies: refCopies } : {}) },
          ...(refModel === 'h3still' ? { video: { ...r.video, model: h3Model ?? null, sampler: h3Sampler ?? null } } : {}) } : r

  const taRef = useRef<HTMLTextAreaElement>(null)
  const [taHeight, setTaHeight] = useState<number | null>(null)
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
    if (isNewImage) {
      const ref = mentions?.refmods[0] ?? null
      return { ...req, prompt: ref ? mentions!.prompt : req.prompt, reference_refmod: ref }
    }
    // a character left over from a remixed reference image must not follow the request into video or edit mode
    const clean = req.reference_refmod ? { ...req, reference_refmod: null } : req
    if (!mentions?.refmods.length) return h3Edit && clean.video.refmods.length ? { ...clean, video: { ...clean.video, refmods: [] } } : clean
    const names = mentions.refmods.slice(0, caps?.max_refmods ?? 1)
    const refmods = names.map((name) => ({ ...(req.video.refmods.find((r) => r.name === name) ?? { name, strength: 1 }),
      ...(h3Edit ? { copies: refCopies } : {}) }))
    return { ...clean, prompt: mentions.prompt, video: { ...clean.video, refmods } }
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
          <textarea
            ref={taRef}
            rows={4}
            style={taHeight ? { height: taHeight } : undefined}
            placeholder={isEdit ? `Describe the change, e.g. "make the dress red"…${h3Edit ? ' (@ to add a character)' : ''}`
              : isVideo ? (source ? 'Describe the motion… (@ to pick a character)' : 'Describe the video… (@ to pick a character)')
              : 'A rough idea is enough… (@ to use a character as the reference image)'}
            value={req.prompt}
            onChange={(e) => { set({ prompt: e.target.value }); detect(e.target.value, e.target.selectionStart) }}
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
            {(caps?.refmods.length ?? 0) > 0 && (
              <Menu label="Character" value={refmod?.name ?? ''}
                display={refmod ? refmodLabel(refmod.name) : 'None'}
                onChange={(name) => setParams({ refmods: name ? [{ name, strength: refmod?.strength ?? 1 }] : [] })}
                options={[
                  { value: '', label: 'None' },
                  ...caps!.refmods.map((m) => ({
                    value: m.name,
                    label: <span className="ref">{m.has_thumbnail && <><img src={refmodThumb(m.name)} alt="" /><img className="big" src={refmodThumb(m.name)} alt="" /></>}{refmodLabel(m.name)}</span>,
                  })),
                ]}>
                {refmod && (
                  <label className="strength">
                    Strength {refmod.strength}
                    <input type="range" min={0} max={2} step={0.1} value={refmod.strength}
                      onChange={(e) => setParams({ refmods: [{ ...refmod, strength: +e.target.value }] })} />
                  </label>
                )}
              </Menu>
            )}
          </>
        ) : null}
        <Options>
          <div className="chips">
            <span className="hint">Detail</span>
            {isVideo && (
              <>
                <Menu label="Quality" display={{ 6: 'Fast', 8: 'Balanced', 10: 'Detailed' }[req.video.steps] ?? `${req.video.steps} steps`}
                  value={req.video.steps} onChange={(v) => setParams({ steps: v })}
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
          {caps && (isVideo || isEdit || hasRef) && (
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
              {isEdit && (
                <Menu label="Edit model" display={shown(caps.edit_models, editModel)} value={editModel ?? ''}
                  onChange={(v) => { setParams({ edit_model: v }); remember({ edit_model: v }) }} options={asOptions(caps.edit_models)} />
              )}
              {hasRef && (
                <Menu label="Character" display={shown(caps.ref_models ?? [], refModel)} value={refModel ?? ''}
                  onChange={(v) => { setParams({ ref_model: v }); remember({ ref_model: v }) }} options={asOptions(caps.ref_models ?? [])} />
              )}
              {snapref && (
                <>
                  <Menu label="Strength" display={refStrength} value={refStrength} onChange={() => {}} options={[]}>
                    <label className="strength solo" title="How strongly the icon is read. 1 = as trained, 0 = off">
                      {refStrength}
                      <input type="range" min={0} max={2} step={0.05} value={refStrength}
                        onChange={(e) => { const v = +e.target.value; setParams({ ref_strength: v }); remember({ ref_strength: v }) }} />
                    </label>
                  </Menu>
                  <Menu label="Fidelity" display={refFidelity} value={refFidelity} onChange={() => {}} options={[]}>
                    <label className="strength solo" title="1 keeps every detail of the icon (the most it goes); lower gives the prompt more room, e.g. to change the outfit">
                      {refFidelity}
                      <input type="range" min={0} max={1} step={0.05} value={refFidelity}
                        onChange={(e) => { const v = +e.target.value; setParams({ ref_fidelity: v }); remember({ ref_fidelity: v }) }} />
                    </label>
                  </Menu>
                </>
              )}
              {h3still && (
                <Menu label="Copies" display={refCopies} value={refCopies} onChange={() => {}} options={[]}>
                  <label className="strength solo" title="How many times the character is injected. More copies hold the face tighter (2–3 is the sweet spot) but cost time and VRAM. Strength itself tops out at 1">
                    {refCopies}
                    <input type="range" min={1} max={4} step={1} value={refCopies}
                      onChange={(e) => {
                        const v = +e.target.value
                        remember({ ref_copies: v })
                        if (h3Edit) setH3({ refmods: req.video.refmods.map((r) => ({ ...r, copies: v })) })
                        else setParams({ ref_copies: v })
                      }} />
                  </label>
                </Menu>
              )}
            </div>
          )}
        </Options>
      </div>
    </form>
  )
}
