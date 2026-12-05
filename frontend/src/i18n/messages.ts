import { en } from './en'
import { de } from './de'
import { es } from './es'
import { fr } from './fr'
import { hi } from './hi'
import { id } from './id'
import { ja } from './ja'
import { ko } from './ko'
import { pt_BR } from './pt-BR'
import { ru } from './ru'
import { zh_CN } from './zh-CN'
import { zh_TW } from './zh-TW'
import { formatPattern } from './format'
import type { MessageKey } from './en'
import type { MessageParams } from './types'

export const languages = {
  en: { label: 'English', messages: en },
  de: { label: 'Deutsch', messages: de },
  es: { label: 'Español', messages: es },
  fr: { label: 'Français', messages: fr },
  hi: { label: 'हिन्दी', messages: hi },
  id: { label: 'Bahasa Indonesia', messages: id },
  ja: { label: '日本語', messages: ja },
  ko: { label: '한국어', messages: ko },
  'pt-BR': { label: 'Português (Brasil)', messages: pt_BR },
  ru: { label: 'Русский', messages: ru },
  'zh-CN': { label: '简体中文', messages: zh_CN },
  'zh-TW': { label: '繁體中文', messages: zh_TW },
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
