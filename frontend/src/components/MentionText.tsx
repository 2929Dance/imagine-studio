import { useState } from 'react'
import { refmodThumb } from '../lib/api'
import type { Capabilities } from '../lib/api'
import { refmodLabel, refmodMentions } from '../lib/presets'

export function MentionText({ text, refmods, caps }: {
  text: string
  refmods: { name: string }[]
  caps?: Capabilities | null
}) {
  const [preview, setPreview] = useState<{ name: string; left: number; top: number } | null>(null)
  const ranges = refmodMentions(text, refmods.map((r) => r.name))
  return <>
    {ranges.map((range, i) => (
      <span key={range.start}>{text.slice(i ? ranges[i - 1].end : 0, range.start)}
        <mark className="mention-mark"
          onMouseEnter={(e) => {
            if (!caps?.refmods.some((r) => r.name === range.name && r.has_thumbnail)) return
            const rect = e.currentTarget.getBoundingClientRect()
            setPreview({ name: range.name, left: Math.max(0, Math.min(rect.left, window.innerWidth - 168)),
              top: Math.max(0, Math.min(rect.bottom + 6, window.innerHeight - 240)) })
          }}
          onMouseLeave={() => setPreview(null)}>{text.slice(range.start, range.end)}</mark>
      </span>
    ))}
    {text.slice(ranges.length ? ranges[ranges.length - 1].end : 0)}
    {preview && <span className="mention-preview mention-preview-fixed" style={{ left: preview.left, top: preview.top }} aria-hidden="true">
      <img src={refmodThumb(preview.name)} alt="" /><span>{refmodLabel(preview.name)}</span>
    </span>}
  </>
}
