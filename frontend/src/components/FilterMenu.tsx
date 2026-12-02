import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ChevronDown, Film, Image, ThumbsDown, ThumbsUp, X } from 'lucide-react'
import { refmodLabel } from '../lib/presets'
import { useClickAway } from '../hooks/useClickAway'
import { Menu } from './PromptMenus'
import { useI18n } from '../i18n/I18nProvider'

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
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const [maxHeight, setMaxHeight] = useState<number>()
  const box = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useClickAway(box, open, close)
  useLayoutEffect(() => {
    if (!open) return
    const main = box.current?.closest('main')
    if (!main) return
    const update = () => {
      const bottom = box.current?.getBoundingClientRect().bottom
      if (bottom !== undefined) setMaxHeight(Math.max(80, main.getBoundingClientRect().bottom - bottom - 10))
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(main)
    window.addEventListener('resize', update)
    return () => { observer.disconnect(); window.removeEventListener('resize', update) }
  }, [open])
  const active = countFilters(value)
  const set = (patch: Partial<Filters>) => onChange({ ...value, ...patch })
  const clear = () => onChange(NO_FILTERS)
  const ratings: [Rating, ReactNode, string][] = [['all', t('all'), t('all')], [1, <ThumbsUp key="liked" aria-hidden="true" />, t('liked')], [-1, <ThumbsDown key="disliked" aria-hidden="true" />, t('disliked')], [0, t('unrated'), t('unrated')]]
  const kinds: [Filters['kind'], ReactNode, string][] = [['all', t('all'), t('all')], ['image', <Image key="image" aria-hidden="true" />, t('images')], ['video', <Film key="video" aria-hidden="true" />, t('videos')]]
  const periods: [Period, string][] = [['all', t('anyTime')], ['today', t('today')], ['7d', t('last7Days')], ['30d', t('last30Days')], ['custom', t('chooseDates')]]
  const characterOptions = [{ value: '', label: t('allCharacters') }, ...characters.map((c) => ({ value: c.name, label: t('itemCount', { name: refmodLabel(c.name) || c.name, count: c.count }) }))]
  const tagOptions = [{ value: '', label: t('allTags') }, ...tags.map((tag) => ({ value: tag.tag, label: t('itemCount', { name: tag.tag, count: tag.count }) }))]

  return (
    <div className="menu" ref={box}>
      <div className="filter-btn">
        <button type="button" className={`chip ${open || active ? 'open' : ''}`} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {t('filter')}{active > 0 && <span className="count">{active}</span>} <ChevronDown className="caret" aria-hidden="true" />
        </button>
        {active > 0 && <button type="button" className="chip clear-x" title={t('clearFilters')} aria-label={t('clearFilters')} onClick={clear}><X aria-hidden="true" /></button>}
      </div>
      {open && (
        <div className="popover down filters" style={{ maxHeight }}>
          <div className="frow"><span>{t('rating')}</span><Seg label={t('rating')} options={ratings} value={value.rating} onChange={(rating) => set({ rating })} /></div>
          <div className="frow"><span>{t('type')}</span><Seg label={t('type')} options={kinds} value={value.kind} onChange={(kind) => set({ kind })} /></div>
          <div className="frow">
            <span>{t('date')}</span>
            <Menu className="filter-select" label={t('date')} showLabel={false} direction="down" floating value={value.period}
              display={periods.find(([v]) => v === value.period)?.[1]}
              options={periods.map(([v, title]) => ({ value: v, label: title }))}
              onChange={(period) => set({ period })} />
          </div>
          {value.period === 'custom' && (
            <div className="frow dates">
              <span />
              <input type="date" aria-label={t('from')} value={value.from} max={value.to || undefined} onChange={(e) => set({ from: e.target.value })} />
              <span className="dash">–</span>
              <input type="date" aria-label={t('to')} value={value.to} min={value.from || undefined} onChange={(e) => set({ to: e.target.value })} />
            </div>
          )}
          {characters.length > 0 && (
            <div className="frow">
              <span>{t('character')}</span>
              <Menu className="filter-select" label={t('character')} showLabel={false} direction="down" floating value={value.character}
                display={characterOptions.find((o) => o.value === value.character)?.label ?? (refmodLabel(value.character) || value.character)}
                options={characterOptions}
                onChange={(character) => set({ character })} />
            </div>
          )}
          {tags.length > 0 && (
            <div className="frow">
              <span>{t('tag')}</span>
              <Menu className="filter-select" label={t('tag')} showLabel={false} direction="down" floating value={value.tag}
                display={tagOptions.find((o) => o.value === value.tag)?.label ?? value.tag}
                options={tagOptions}
                onChange={(tag) => set({ tag })} />
            </div>
          )}
          <button type="button" className="ghost" disabled={!active} onClick={clear}>{t('clearFilters')}</button>
        </div>
      )}
    </div>
  )
}
