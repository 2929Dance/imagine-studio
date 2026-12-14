import type { Asset, Capabilities, ModelOption } from '../lib/api'
import { CopyButton } from './CopyButton'
import { aspectLabel, promptWithMentions } from '../lib/presets'
import { MentionText } from './MentionText'
import { useI18n } from '../i18n/I18nProvider'

const labelOf = (list: ModelOption[] | undefined, id: string) => list?.find((o) => o.id === id)?.label ?? id
const h3Label = (caps: Capabilities | null, id: string) => labelOf(caps?.h3_models, id)

/** The models an asset was made with. Unsupported legacy metadata is shown as unknown. */
function modelsUsed(a: Asset, caps: Capabilities | null): string | null {
  const p = a.params
  if (a.kind === 'video') {
    return [h3Label(caps, p.h3_model ?? 'unknown'), labelOf(caps?.h3_samplers, p.h3_sampler ?? 'unknown')].join(' · ')
  }
  if (p.image_model) {
    const image = labelOf(caps?.image_models, p.image_model)
    if (p.image_model === 'moss' && p.moss_model) {
      return [image, labelOf(caps?.moss_models, p.moss_model)].join(' · ')
    }
    if (p.image_model === 'h3still' && p.h3_model) {
      return [image, h3Label(caps, p.h3_model)].join(' · ')
    }
    return image
  }
  return null
}

/** Prompt, enhanced prompt and generation parameters of an asset. */
export function AssetInfo({ a, caps = null }: { a: Asset; caps?: Capabilities | null }) {
  const { locale, t } = useI18n()
  const p = a.params
  const refs = p.refmods ?? []
  const typed = promptWithMentions(a.user_prompt, refs)
  const models = modelsUsed(a, caps)
  return (
    <div className="details">
      <div className="field"><b>{t('prompt')}</b> <CopyButton text={typed} label={t('copyPrompt')} /><p><MentionText text={typed} refmods={refs} caps={caps} /></p></div>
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
