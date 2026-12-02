import type { Asset, Capabilities, ModelOption } from '../lib/api'
import { CopyButton } from './CopyButton'
import { aspectLabel, promptWithMentions } from '../lib/presets'
import { MentionText } from './MentionText'
import { useI18n } from '../i18n/I18nProvider'

const labelOf = (list: ModelOption[] | undefined, id: string) => list?.find((o) => o.id === id)?.label ?? id
const h3Label = (caps: Capabilities | null, id: string) =>
  id === 'default' ? 'MiniMax H3 + LoRAs' : id === 'silktie' ? 'SilkTie' : labelOf(caps?.h3_models, id)

/** The models an asset was made with. Videos from before the choice existed used the defaults; plain images have none to show. */
function modelsUsed(a: Asset, caps: Capabilities | null, t: ReturnType<typeof useI18n>['t']): string | null {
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
    return tuned ? t('tunedModel', { name: label, strength: p.ref_strength ?? '', fidelity: p.ref_fidelity ?? '' }) : label
  }
  return null
}

/** Prompt, enhanced prompt and generation parameters of an asset. */
export function AssetInfo({ a, caps = null }: { a: Asset; caps?: Capabilities | null }) {
  const { locale, t } = useI18n()
  const p = a.params
  const refs = p.refmods ?? (p.reference_refmod ? [{ name: p.reference_refmod }] : [])
  const typed = promptWithMentions(a.user_prompt, refs)
  const models = modelsUsed(a, caps, t)
  return (
    <div className="details">
      <div className="field"><b>{t('prompt')}</b> <CopyButton text={typed} /><p><MentionText text={typed} refmods={refs} caps={caps} /></p></div>
      {a.enhanced_prompt && <div className="field"><b>{t('enhanced')}</b> <CopyButton text={a.enhanced_prompt} /><p className="enh">{a.enhanced_prompt}</p></div>}
      <p className="hint">
        {t('metadataSeed', { value: p.seed ?? '' })} · {p.aspect_ratio ? aspectLabel(p.aspect_ratio, locale) : p.aspect_ratio}{p.duration ? ` · ${t('metadataSeconds', { value: p.duration, mode: p.mode ?? '' })}` : ''}
        {p.fps ? ` · ${t('metadataFps', { value: p.fps })}` : ''}{p.upscale > 1 ? ` · ${t('metadataUpscale', { value: p.upscale })}` : ''}
        {models ? ` · ${models}` : ''}
        {p.refmods?.length ? ` · ${p.refmods.map((r: any) => r.name).join(', ')}` : ''}
        {a.timings.render_s ? ` · ${t('metadataRender', { value: a.timings.render_s })}` : ''}
      </p>
    </div>
  )
}
