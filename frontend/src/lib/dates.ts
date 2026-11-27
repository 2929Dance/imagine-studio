export const dayKey = (t: number) => {
  const d = new Date(t)
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`
}

export function dayLabel(t: number): string {
  const day = new Date(t)
  const today = new Date()
  const diff = Math.round((new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime()
    - new Date(day.getFullYear(), day.getMonth(), day.getDate()).getTime()) / 86400000)
  if (diff === 0) return 'Today'
  if (diff === 1) return 'Yesterday'
  return day.toLocaleDateString(undefined, {
    weekday: diff < 7 ? 'long' : undefined, month: 'short', day: 'numeric',
    year: day.getFullYear() === today.getFullYear() ? undefined : 'numeric',
  })
}
