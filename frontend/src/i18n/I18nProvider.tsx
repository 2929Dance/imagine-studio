import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { formatMessage, isLocale } from './messages'
import type { Locale, MessageKey, MessageParams } from './messages'

const STORAGE_KEY = 'imagine-language'

interface I18n {
  locale: Locale
  setLocale: (locale: Locale) => void
  t: (key: MessageKey, params?: MessageParams) => string
}

const I18nContext = createContext<I18n | null>(null)

function initialLocale(): Locale {
  const saved = localStorage.getItem(STORAGE_KEY)
  return saved && isLocale(saved) ? saved : 'en'
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setCurrentLocale] = useState<Locale>(initialLocale)
  const setLocale = useCallback((next: Locale) => {
    localStorage.setItem(STORAGE_KEY, next)
    setCurrentLocale(next)
  }, [])
  useEffect(() => { document.documentElement.lang = locale }, [locale])
  const value = useMemo<I18n>(() => ({
    locale, setLocale, t: (key, params) => formatMessage(locale, key, params),
  }), [locale, setLocale])
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useI18n(): I18n {
  const value = useContext(I18nContext)
  if (!value) throw new Error('useI18n requires I18nProvider')
  return value
}
