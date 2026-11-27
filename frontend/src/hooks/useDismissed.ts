import { useCallback, useEffect, useState } from 'react'

const KEY = 'imagine.dismissedJobs'
const read = (): Set<string> => {
  try { return new Set(JSON.parse(localStorage.getItem(KEY) ?? '[]') as string[]) } catch { return new Set() }
}

/** Failed jobs the user dismissed; persisted so they stay gone after a reload and in sync across views. */
export function useDismissed(): [Set<string>, (id: string) => void] {
  const [ids, setIds] = useState<Set<string>>(read)
  useEffect(() => {
    const sync = () => setIds(read())
    window.addEventListener('imagine-dismissed', sync)
    window.addEventListener('storage', sync)
    return () => { window.removeEventListener('imagine-dismissed', sync); window.removeEventListener('storage', sync) }
  }, [])
  const dismiss = useCallback((id: string) => {
    const next = read().add(id)
    localStorage.setItem(KEY, JSON.stringify([...next].slice(-200)))
    window.dispatchEvent(new Event('imagine-dismissed'))
  }, [])
  return [ids, dismiss]
}
