import { useCallback, useEffect, useState } from 'react'

const KEY = 'imagine.generationChoices'

/** The last model, sampler and edit model picked in the generation options. Unset means the server's default. */
export interface Choices {
  h3_model?: string; h3_sampler?: string; edit_model?: string; ref_model?: string
  ref_strength?: number; ref_fidelity?: number; ref_copies?: number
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
