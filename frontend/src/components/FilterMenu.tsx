import { useCallback, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ChevronDown, Film, Image, ThumbsDown, ThumbsUp, X } from 'lucide-react'
import { refmodLabel } from '../lib/presets'
import { useClickAway } from '../hooks/useClickAway'

export type Rating = 'all' | 1 | -1 | 0
export type Period = 'all' | 'today' | '7d' | '30d' | 'custom'
export interface Filters { rating: Rating; kind: 'all' | 'image' | 'video'; tag: string; character: string; period: Period; from: string; to: string }
export const NO_FILTERS: Filters = { rating: 'all', kind: 'all', tag: '', character: '', period: 'all', from: '', to: '' }

export const countFilters = (f: Filters) => [f.rating !== 'all', f.kind !== 'all', f.tag !== '', f.character !== '', f.period !== 'all'].filter(Boolean).length

const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate())
const dayStart = (s: string) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d) }

/** The filter's time range as ISO bounds (the end is exclusive); a custom range may leave either end open. */
export function periodRange(f: Pick<Filters, 'period' | 'from' | 'to'>): { since?: string; until?: string } {
  const today = startOfDay(new Date())
  const daysAgo = (n: number) => new Date(today.getFullYear(), today.getMonth(), today.getDate() - n)
  switch (f.period) {
    case 'today': return { since: today.toISOString() }
    case '7d': return { since: daysAgo(6).toISOString() }
    case '30d': return { since: daysAgo(29).toISOString() }
    case 'custom': {
      const to = f.to ? dayStart(f.to) : null
      return {
        since: f.from ? dayStart(f.from).toISOString() : undefined,
        until: to ? new Date(to.getFullYear(), to.getMonth(), to.getDate() + 1).toISOString() : undefined,
      }
    }
    default: return {}
  }
}

const RATINGS: [Rating, ReactNode, string][] = [['all', 'All', 'All'], [1, <ThumbsUp key="liked" aria-hidden="true" />, 'Liked'], [-1, <ThumbsDown key="disliked" aria-hidden="true" />, 'Disliked'], [0, 'Unrated', 'Unrated']]
const KINDS: [Filters['kind'], ReactNode, string][] = [['all', 'All', 'All'], ['image', <Image key="image" aria-hidden="true" />, 'Images'], ['video', <Film key="video" aria-hidden="true" />, 'Videos']]
const PERIODS: [Period, string, string][] = [
  ['all', 'Any', 'Any time'], ['today', 'Today', 'Today'], ['7d', '7 days', 'The last 7 days'], ['30d', '30 days', 'The last 30 days'], ['custom', 'Custom', 'Choose dates'],
]

function Seg<T extends string | number>({ label, options, value, onChange }: {
  label: string; options: [T, ReactNode, string][]; value: T; onChange: (v: T) => void
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map(([v, text, title]) => (
        <button type="button" key={String(v)} className={value === v ? 'on' : ''} title={title} aria-label={title} aria-pressed={value === v} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  )
}

/** "Filter" button with an active-filter count, a quick clear button and a popover to configure the filters. */
export function FilterMenu({ value, onChange, characters, tags }: {
  value: Filters
  onChange: (f: Filters) => void
  characters: { name: string; count: number }[]
  tags: { tag: string; count: number }[]
}) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useClickAway(box, open, close)
  const active = countFilters(value)
  const set = (patch: Partial<Filters>) => onChange({ ...value, ...patch })
  const clear = () => onChange(NO_FILTERS)

  return (
    <div className="menu" ref={box}>
      <div className="filter-btn">
        <button type="button" className={`chip ${open || active ? 'open' : ''}`} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          Filter{active > 0 && <span className="count">{active}</span>} <ChevronDown className="caret" aria-hidden="true" />
        </button>
        {active > 0 && <button type="button" className="chip clear-x" title="Clear filters" aria-label="Clear filters" onClick={clear}><X aria-hidden="true" /></button>}
      </div>
      {open && (
        <div className="popover down filters">
          <div className="frow"><span>Rating</span><Seg label="Rating" options={RATINGS} value={value.rating} onChange={(rating) => set({ rating })} /></div>
          <div className="frow"><span>Type</span><Seg label="Type" options={KINDS} value={value.kind} onChange={(kind) => set({ kind })} /></div>
          <div className="frow">
            <span>Date</span>
            <select value={value.period} aria-label="Date" onChange={(e) => set({ period: e.target.value as Period })}>
              {PERIODS.map(([v, , title]) => <option key={v} value={v}>{title}</option>)}
            </select>
          </div>
          {value.period === 'custom' && (
            <div className="frow dates">
              <span />
              <input type="date" aria-label="From" value={value.from} max={value.to || undefined} onChange={(e) => set({ from: e.target.value })} />
              <span className="dash">–</span>
              <input type="date" aria-label="To" value={value.to} min={value.from || undefined} onChange={(e) => set({ to: e.target.value })} />
            </div>
          )}
          {characters.length > 0 && (
            <div className="frow">
              <span>Character</span>
              <select value={value.character} aria-label="Character" onChange={(e) => set({ character: e.target.value })}>
                <option value="">All characters</option>
                {characters.map((c) => <option key={c.name} value={c.name}>{refmodLabel(c.name) || c.name} ({c.count})</option>)}
              </select>
            </div>
          )}
          {tags.length > 0 && (
            <div className="frow">
              <span>Tag</span>
              <select value={value.tag} aria-label="Tag" onChange={(e) => set({ tag: e.target.value })}>
                <option value="">All tags</option>
                {tags.map((t) => <option key={t.tag} value={t.tag}>{t.tag} ({t.count})</option>)}
              </select>
            </div>
          )}
          <button type="button" className="ghost" disabled={!active} onClick={clear}>Clear filters</button>
        </div>
      )}
    </div>
  )
}
