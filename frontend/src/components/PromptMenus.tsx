import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { useClickAway } from '../hooks/useClickAway'

interface Opt<T> { value: T; label: React.ReactNode; title?: string; disabled?: boolean }

/** A compact button showing the current value; clicking opens a list above it. */
export function Menu<T>({ label, display, options, value, onChange, children, direction = 'up', showLabel = true, className = '' }: {
  label: string
  display: React.ReactNode
  options: Opt<T>[]
  value: T
  onChange: (v: T) => void
  children?: React.ReactNode
  direction?: 'up' | 'down'
  showLabel?: boolean
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const focusOnOpen = useRef(false)
  const close = useCallback(() => setOpen(false), [])
  useClickAway(ref, open, close)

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
        <div ref={list} className={`popover ${direction === 'down' ? 'down' : ''}`}>
          {options.map((o, i) => (
            <button type="button" key={i} className={o.value === value ? 'on' : ''} title={o.title} disabled={o.disabled}
              aria-pressed={showLabel ? undefined : o.value === value}
              onClick={() => { onChange(o.value); setOpen(false); trigger.current?.focus() }}>{o.label}</button>
          ))}
          {children}
        </div>
      )}
    </div>
  )
}

/** "Options" button that opens a panel above it; stays open while its own menus are used. */
export function Options({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useClickAway(ref, open, close)
  return (
    <div className="menu" ref={ref}>
      <button type="button" className={`chip ${open ? 'open' : ''}`} onClick={() => setOpen(!open)}>
        Options <ChevronDown className="caret" aria-hidden="true" />
      </button>
      {open && <div className="popover details">{children}</div>}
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
