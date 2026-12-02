import { en } from './en'
import { es } from './es'
import { ja } from './ja'
import { formatPattern } from './format'
import type { MessageKey } from './en'
import type { MessageParams } from './types'

export const languages = {
  en: { label: 'English', messages: en },
  ja: { label: '日本語', messages: ja },
  es: { label: 'Español', messages: es },
}
export type Locale = keyof typeof languages
export type { MessageKey } from './en'
export type { MessageParams } from './types'

export function isLocale(value: string): value is Locale {
  return Object.hasOwn(languages, value)
}

export function formatMessage(locale: Locale, key: MessageKey, params: MessageParams = {}): string {
  return formatPattern(locale, languages[locale].messages[key], params)
}

export function statusLabel(locale: Locale, status: string): string {
  switch (status) {
    case 'queued': case 'running': case 'done': case 'failed': case 'cancelled':
    case 'enhancing': case 'rendering': case 'saving':
      return formatMessage(locale, status)
    default:
      return status
  }
}
