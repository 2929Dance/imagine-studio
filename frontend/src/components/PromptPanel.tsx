import { useId } from 'react'
import type { ReactNode } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'

export function PromptPanel({ open, onToggle, children }: {
  open: boolean
  onToggle: () => void
  children: ReactNode
}) {
  const id = useId()
  return (
    <div className={`prompt-panel ${open ? 'expanded' : ''}`}>
      <button type="button" className="prompt-panel-toggle" aria-expanded={open} aria-controls={id} onClick={onToggle}>
        {open ? <ChevronDown aria-hidden="true" /> : <ChevronUp aria-hidden="true" />}
        {open ? 'Hide generation panel' : 'Show generation panel'}
      </button>
      <div id={id} className="prompt-panel-content">{children}</div>
    </div>
  )
}
