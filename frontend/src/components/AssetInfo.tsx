import type { Asset } from '../lib/api'
import { CopyButton } from './CopyButton'
import { promptWithMentions } from '../lib/presets'

/** Prompt, enhanced prompt and generation parameters of an asset. */
export function AssetInfo({ a }: { a: Asset }) {
  const p = a.params
  const typed = promptWithMentions(a.user_prompt, p.refmods)
  return (
    <div className="details">
      <div className="field"><b>Prompt</b> <CopyButton text={typed} /><p>{typed}</p></div>
      {a.enhanced_prompt && <div className="field"><b>Enhanced</b> <CopyButton text={a.enhanced_prompt} /><p className="enh">{a.enhanced_prompt}</p></div>}
      <p className="hint">
        seed {p.seed} · {p.aspect_ratio}{p.duration ? ` · ${p.duration}s ${p.mode}` : ''}
        {p.fps ? ` · ${p.fps} fps` : ''}{p.upscale > 1 ? ` · ${p.upscale}x upscale` : ''}
        {p.refmods?.length ? ` · ${p.refmods.map((r: any) => r.name).join(', ')}` : ''}
        {a.timings.render_s ? ` · ${a.timings.render_s}s render` : ''}
      </p>
    </div>
  )
}
