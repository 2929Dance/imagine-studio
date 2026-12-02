import { useId } from 'react'
import type { ReactNode } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'
import { useI18n } from '../i18n/I18nProvider'

export function PromptPanel({ open, onToggle, children }: {
  open: boolean
  onToggle: () => void
  children: ReactNode
}) {
  const id = useId()
  const { t } = useI18n()
  return (
    <div className={`prompt-panel ${open ? 'expanded' : ''}`}>
      <button type="button" className="prompt-panel-toggle" aria-expanded={open} aria-controls={id} onClick={onToggle}>
        {open ? <ChevronDown aria-hidden="true" /> : <ChevronUp aria-hidden="true" />}
        {t(open ? 'hidePanel' : 'showPanel')}
      </button>
      <div id={id} className="prompt-panel-content">{children}</div>
    </div>
  )
}
