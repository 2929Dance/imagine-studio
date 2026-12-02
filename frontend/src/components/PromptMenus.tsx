import { useCallback, useRef, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { useClickAway } from '../hooks/useClickAway'

interface Opt<T> { value: T; label: React.ReactNode; title?: string; disabled?: boolean }

/** A compact button showing the current value; clicking opens a list above it. */
export function Menu<T>({ label, display, options, value, onChange, children }: {
  label: string
  display: React.ReactNode
  options: Opt<T>[]
  value: T
  onChange: (v: T) => void
  children?: React.ReactNode
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useClickAway(ref, open, close)

  return (
    <div className="menu" ref={ref}>
      <button type="button" className={`chip ${open ? 'open' : ''}`} title={label} onClick={() => setOpen(!open)}>
        <span className="hint">{label}</span> {display} <ChevronDown className="caret" aria-hidden="true" />
      </button>
      {open && (
        <div className="popover">
          {options.map((o, i) => (
            <button type="button" key={i} className={o.value === value ? 'on' : ''} title={o.title} disabled={o.disabled}
              onClick={() => { onChange(o.value); setOpen(false) }}>{o.label}</button>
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
