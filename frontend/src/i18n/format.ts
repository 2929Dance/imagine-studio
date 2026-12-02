import type { Message, MessageParams } from './types'

export function formatPattern(locale: string, entry: Message, params: MessageParams = {}): string {
  let template: string
  if (typeof entry === 'string') {
    template = entry
  } else {
    if (typeof params.count !== 'number') throw new Error('Plural message requires a numeric count')
    const category = params.count === 0 && entry.zero ? 'zero' : new Intl.PluralRules(locale).select(params.count)
    template = entry[category] ?? entry.other
  }
  return template.replace(/\{(\w+)\}/g, (_, name: string) => {
    const value = params[name]
    if (value === undefined) throw new Error(`Missing message parameter: ${name}`)
    return typeof value === 'number' ? new Intl.NumberFormat(locale).format(value) : value
  })
}
