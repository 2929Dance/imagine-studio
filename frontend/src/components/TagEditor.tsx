import { useEffect, useState } from 'react'
import { Sparkles, X } from 'lucide-react'
import { api } from '../lib/api'
import { useI18n } from '../i18n/I18nProvider'

/** Chips for an asset's tags, with free-text add (suggesting existing tags) and LLM auto-tagging. */
export function TagEditor({ id, initial, onChanged, onPick }: { id: string; initial: string[]; onChanged: () => void; onPick?: (tag: string) => void }) {
  const { t: translate } = useI18n()
  const [tags, setTags] = useState(initial)
  const [known, setKnown] = useState<string[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')

  useEffect(() => { api.tags().then((t) => setKnown(t.map((x) => x.tag))).catch(() => {}) }, [tags])

  const save = async (next: string[]) => {
    const prev = tags
    setTags(next)
    try {
      setTags((await api.setTags(id, next)).tags ?? [])
      onChanged()
    } catch (e) {
      setTags(prev)
      setNote((e as Error).message)
    }
  }
  const add = () => {
    const parts = text.split(',').map((t) => t.trim().toLowerCase()).filter(Boolean)
    setText('')
    const next = [...new Set([...tags, ...parts])]
    if (next.length !== tags.length) save(next)
  }
  const auto = async () => {
    setBusy(true)
    setNote('')
    try {
      const a = await api.autoTag(id)
      const found = (a.tags ?? []).filter((t) => !tags.includes(t))
      setTags(a.tags ?? [])
      setNote(found.length ? translate('addedTags', { names: found.join(', ') }) : translate(known.length ? 'noTagMatches' : 'addTagsFirst'))
      onChanged()
    } catch (e) {
      setNote((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="tags">
      {tags.map((t) => (
        <span key={t} className="tag">
          {onPick
            ? <button type="button" className="tag-name" title={translate('showTagged', { name: t })} onClick={() => onPick(t)}>{t}</button>
            : t}
          <button type="button" aria-label={translate('removeNamed', { name: t })} onClick={() => save(tags.filter((x) => x !== t))}><X aria-hidden="true" /></button>
        </span>
      ))}
      <input list={`tags-${id}`} value={text} placeholder={translate('tagPlaceholder')} aria-label={translate('newTag')} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); add() } }} onBlur={add} />
      <datalist id={`tags-${id}`}>{known.filter((k) => !tags.includes(k)).map((k) => <option key={k} value={k} />)}</datalist>
      <button type="button" className="ghost" disabled={busy} onClick={auto} title={translate('autoTagHelp')}>
        {busy ? translate('tagging') : <><Sparkles aria-hidden="true" /> {translate('autoTag')}</>}
      </button>
      {note && <small className="hint">{note}</small>}
    </div>
  )
}
