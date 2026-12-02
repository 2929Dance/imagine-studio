import type { Asset, Capabilities, ModelOption } from '../lib/api'
import { CopyButton } from './CopyButton'
import { promptWithMentions } from '../lib/presets'
import { MentionText } from './MentionText'

const labelOf = (list: ModelOption[] | undefined, id: string) => list?.find((o) => o.id === id)?.label ?? id
const h3Label = (caps: Capabilities | null, id: string) =>
  id === 'default' ? 'MiniMax H3 + LoRAs' : id === 'silktie' ? 'SilkTie' : labelOf(caps?.h3_models, id)

/** The models an asset was made with. Videos from before the choice existed used the defaults; plain images have none to show. */
function modelsUsed(a: Asset, caps: Capabilities | null): string | null {
  const p = a.params
  if (a.kind === 'video') {
    return [h3Label(caps, p.h3_model ?? 'default'), labelOf(caps?.h3_samplers, p.h3_sampler ?? 'default')].join(' · ')
  }
  if (p.image_model) {
    return labelOf(caps?.image_models, p.image_model)
  }
  if (p.op === 'edit' && p.edit_model) {
    const label = labelOf(caps?.image_models, p.edit_model)
    const tuned = p.edit_model === 'snapref' && (p.ref_strength !== 1 || p.ref_fidelity !== 1)  // only when it differs from as trained
    return tuned ? `${label} (strength ${p.ref_strength}, fidelity ${p.ref_fidelity})` : label
  }
  return null
}

/** Prompt, enhanced prompt and generation parameters of an asset. */
export function AssetInfo({ a, caps = null }: { a: Asset; caps?: Capabilities | null }) {
  const p = a.params
  const refs = p.refmods ?? (p.reference_refmod ? [{ name: p.reference_refmod }] : [])
  const typed = promptWithMentions(a.user_prompt, refs)
  const models = modelsUsed(a, caps)
  return (
    <div className="details">
      <div className="field"><b>Prompt</b> <CopyButton text={typed} /><p><MentionText text={typed} refmods={refs} caps={caps} /></p></div>
      {a.enhanced_prompt && <div className="field"><b>Enhanced</b> <CopyButton text={a.enhanced_prompt} /><p className="enh">{a.enhanced_prompt}</p></div>}
      <p className="hint">
        seed {p.seed} · {p.aspect_ratio}{p.duration ? ` · ${p.duration}s ${p.mode}` : ''}
        {p.fps ? ` · ${p.fps} fps` : ''}{p.upscale > 1 ? ` · ${p.upscale}x upscale` : ''}
        {models ? ` · ${models}` : ''}
        {p.refmods?.length ? ` · ${p.refmods.map((r: any) => r.name).join(', ')}` : ''}
        {a.timings.render_s ? ` · ${a.timings.render_s}s render` : ''}
      </p>
    </div>
  )
}
