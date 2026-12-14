import { useCallback, useEffect, useState } from 'react'

const KEY = 'imagine.generationChoices'

/** The last sampler and refmod copies picked in the generation options. */
export interface Choices {
  h3_model?: string; h3_sampler?: string; ref_copies?: number
  image_model?: 'moss' | 'h3still'; moss_model?: string
}

const read = (): Choices => {
  try { return JSON.parse(localStorage.getItem(KEY) ?? '{}') as Choices } catch { return {} }
}

/** Remembered across reloads and shared by every prompt bar (the gallery's and the focus view's). */
export function useChoices(): [Choices, (patch: Choices) => void] {
  const [choices, setChoices] = useState<Choices>(read)
  useEffect(() => {
    const sync = () => setChoices(read())
    window.addEventListener('imagine-choices', sync)
    window.addEventListener('storage', sync)
    return () => { window.removeEventListener('imagine-choices', sync); window.removeEventListener('storage', sync) }
  }, [])
  const remember = useCallback((patch: Choices) => {
    localStorage.setItem(KEY, JSON.stringify({ ...read(), ...patch }))
    window.dispatchEvent(new Event('imagine-choices'))
  }, [])
  return [choices, remember]
}
