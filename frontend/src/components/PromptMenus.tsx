import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { useClickAway } from '../hooks/useClickAway'
import { useI18n } from '../i18n/I18nProvider'

interface Opt<T> { value: T; label: React.ReactNode; title?: string; disabled?: boolean }

/** A compact button showing the current value; clicking opens a list above it. */
export function Menu<T>({ label, display, options, value, onChange, children, direction = 'up', showLabel = true, className = '', floating = false, closeOnSelect = true }: {
  label: string
  display: React.ReactNode
  options: Opt<T>[]
  value: T
  onChange: (v: T) => void
  children?: React.ReactNode
  direction?: 'up' | 'down'
  showLabel?: boolean
  className?: string
  floating?: boolean
  closeOnSelect?: boolean
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [position, setPosition] = useState<React.CSSProperties>()
  const [offset, setOffset] = useState(0)
  const focusOnOpen = useRef(false)
  const close = useCallback(() => setOpen(false), [])
  useClickAway(ref, open, close)

  useLayoutEffect(() => {
    if (!open || floating || !ref.current || !list.current) return
    const update = () => {
      if (!ref.current || !list.current) return
      const left = ref.current.getBoundingClientRect().left
      const width = list.current.getBoundingClientRect().width
      setOffset(Math.max(8, Math.min(left, window.innerWidth - width - 8)) - left)
    }
    update()
    const frame = requestAnimationFrame(update)
    const observer = new ResizeObserver(update)
    observer.observe(list.current)
    observer.observe(ref.current)
    if (ref.current.parentElement) observer.observe(ref.current.parentElement)
    window.addEventListener('resize', update)
    return () => { cancelAnimationFrame(frame); observer.disconnect(); window.removeEventListener('resize', update) }
  }, [open, floating])

  useLayoutEffect(() => {
    if (!open || !floating || !trigger.current || !list.current) return
    const update = () => {
      if (!trigger.current || !list.current) return
      const rect = trigger.current.getBoundingClientRect()
      const below = window.innerHeight - rect.bottom - 6
      const above = rect.top - 6
      const height = Math.min(240, list.current.scrollHeight + 2)
      const up = below < height && above > below
      setPosition({
        left: Math.max(8, Math.min(rect.left, window.innerWidth - rect.width - 8)), width: rect.width,
        top: up ? 'auto' : rect.bottom + 6,
        bottom: up ? window.innerHeight - rect.top + 6 : 'auto',
        maxHeight: Math.max(0, Math.min(240, up ? above : below)),
      })
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(trigger.current)
    window.addEventListener('resize', update)
    window.addEventListener('scroll', update, true)
    return () => { observer.disconnect(); window.removeEventListener('resize', update); window.removeEventListener('scroll', update, true) }
  }, [open, floating, options.length])

  useEffect(() => {
    if (open && focusOnOpen.current) {
      focusOnOpen.current = false
      const buttons = list.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')
      const selected = list.current?.querySelector<HTMLButtonElement>('button.on:not(:disabled)')
      const first = selected ?? buttons?.[0]
      first?.focus()
    }
  }, [open])

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape' && open) {
      e.stopPropagation()
      setOpen(false)
      trigger.current?.focus()
    } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key) && e.target instanceof HTMLButtonElement) {
      if (!open && (e.key === 'Home' || e.key === 'End')) return
      e.preventDefault()
      if (!open) {
        focusOnOpen.current = true
        setOpen(true)
        return
      }
      const buttons = Array.from(list.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? [])
      if (!buttons.length) return
      const index = buttons.findIndex((button) => button === document.activeElement)
      const next = e.key === 'Home' ? 0 : e.key === 'End' ? buttons.length - 1
        : index < 0 ? (e.key === 'ArrowDown' ? 0 : buttons.length - 1)
          : (index + (e.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length
      buttons[next].focus()
    }
  }

  return (
    <div className={`menu ${className}`} ref={ref} onKeyDown={onKeyDown}>
      <button ref={trigger} type="button" className={`chip ${open ? 'open' : ''}`} title={label}
        aria-label={showLabel ? undefined : `${label}: ${display}`}
        aria-expanded={open} onClick={() => { focusOnOpen.current = !open && !showLabel; setOpen(!open) }}>
        {showLabel && <><span className="hint">{label}</span> </>}<span className="menu-value">{display}</span> <ChevronDown className="caret" aria-hidden="true" />
      </button>
      {open && (
        <div ref={list} className={`popover ${direction === 'down' ? 'down' : ''}`}
          style={floating ? position ?? { visibility: 'hidden' } : { left: offset }}>
          {options.map((o, i) => (
            <button type="button" key={i} className={o.value === value ? 'on' : ''} title={o.title} disabled={o.disabled}
              aria-pressed={showLabel ? undefined : o.value === value}
              onClick={() => {
                onChange(o.value)
                if (closeOnSelect) { setOpen(false); trigger.current?.focus() }
              }}>{o.label}</button>
          ))}
          {children}
        </div>
      )}
    </div>
  )
}

/** "Options" button that opens a panel above it; stays open while its own menus are used. */
export function Options({ children }: { children: React.ReactNode }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const [offset, setOffset] = useState(0)
  const close = useCallback(() => setOpen(false), [])
  useClickAway(ref, open, close)
  useLayoutEffect(() => {
    if (!open || !ref.current || !panel.current) return
    const update = () => {
      if (!ref.current || !panel.current) return
      const left = ref.current.getBoundingClientRect().left
      const width = panel.current.getBoundingClientRect().width
      setOffset(Math.max(8, Math.min(left, window.innerWidth - width - 8)) - left)
    }
    update()
    const frame = requestAnimationFrame(update)
    const observer = new ResizeObserver(update)
    observer.observe(panel.current)
    observer.observe(ref.current)
    if (ref.current.parentElement) observer.observe(ref.current.parentElement)
    window.addEventListener('resize', update)
    return () => { cancelAnimationFrame(frame); observer.disconnect(); window.removeEventListener('resize', update) }
  }, [open])
  return (
    <div className="menu" ref={ref}>
      <button type="button" className={`chip ${open ? 'open' : ''}`} aria-expanded={open} onClick={() => setOpen(!open)}>
        {t('options')} <ChevronDown className="caret" aria-hidden="true" />
      </button>
      {open && <div ref={panel} className="popover details" style={{ left: offset }}>{children}</div>}
    </div>
  )
}

export const Toggle = ({ on, onChange, children, title, disabled }: {
  on: boolean; onChange: (v: boolean) => void; children: React.ReactNode; title?: string; disabled?: boolean
}) => (
  <button type="button" className={`chip toggle ${on ? 'on' : ''}`} title={title} disabled={disabled} onClick={() => onChange(!on)}>
    {children}
  </button>
)
