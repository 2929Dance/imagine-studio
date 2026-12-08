import { useEffect, useRef, useState } from 'react'
import { useI18n } from '../i18n/I18nProvider'

function copyWithSelection(text: string) {
  const previous = document.activeElement
  const input = document.createElement('textarea')
  input.value = text
  input.readOnly = true
  Object.assign(input.style, { position: 'fixed', top: '0', left: '0', opacity: '0', pointerEvents: 'none' })
  document.body.appendChild(input)
  try {
    input.focus()
    input.select()
    input.setSelectionRange(0, input.value.length)
    if (!document.execCommand('copy')) throw new Error('Browser refused the copy command')
  } finally {
    input.remove()
    if (previous instanceof HTMLElement) previous.focus({ preventScroll: true })
  }
}

export function CopyButton({ text, label }: { text: string; label?: string }) {
  const { t } = useI18n()
  const [status, setStatus] = useState<'idle' | 'copied' | 'failed'>('idle')
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current) }, [])

  const copy = async () => {
    if (timer.current) clearTimeout(timer.current)
    try {
      if (navigator.clipboard?.writeText) {
        try {
          await navigator.clipboard.writeText(text)
        } catch (error) {
          console.warn('Clipboard API failed; trying selection-based copy', error)
          copyWithSelection(text)
        }
      } else {
        copyWithSelection(text)
      }
      setStatus('copied')
    } catch (error) {
      console.error('Could not copy text:', error)
      setStatus('failed')
    }
    timer.current = setTimeout(() => setStatus('idle'), 3000)
  }

  return (
    <button type="button" className="copy" onClick={copy} aria-live="polite"
      aria-label={status === 'copied' ? t('copied') : status === 'failed' ? t('copyFailed') : (label ?? t('copy'))}
      title={status === 'failed' ? t('copyFailedHelp') : status === 'copied' ? t('copied') : (label ?? t('copy'))}>
      {t(status === 'copied' ? 'copied' : status === 'failed' ? 'copyFailed' : 'copy')}
    </button>
  )
}
