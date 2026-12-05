import assert from 'node:assert/strict'
import { readFile, readdir } from 'node:fs/promises'
import test from 'node:test'
import { transformWithOxc } from 'vite'

async function load(file) {
  const source = await readFile(new URL(`../src/i18n/${file}.ts`, import.meta.url), 'utf8')
  const { code: js, errors } = await transformWithOxc(source, `${file}.ts`)
  assert.deepEqual(errors, [])
  return import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`)
}

test('locale-aware plural categories, number formatting and word order', async () => {
  const { formatPattern } = await load('format')
  const en = { one: '{count} item', other: '{count} items' }
  const es = { one: '{count} elemento', other: '{count} elementos' }
  const ja = { other: 'アイテム{count}件' }
  assert.equal(formatPattern('en', en, { count: 0 }), '0 items')
  assert.equal(formatPattern('en', en, { count: 1 }), '1 item')
  assert.equal(formatPattern('es', es, { count: 1 }), '1 elemento')
  assert.equal(formatPattern('es', es, { count: 2 }), '2 elementos')
  assert.equal(formatPattern('es', es, { count: 12345 }), '12.345 elementos')
  assert.equal(formatPattern('es', '{value} MP', { value: 0.4 }), '0,4 MP')
  assert.equal(formatPattern('ja', ja, { count: 1 }), 'アイテム1件')
  assert.equal(formatPattern('ja', ja, { count: 12345 }), 'アイテム12,345件')
  const pl = { one: 'one', few: 'few', many: 'many', other: 'other' }
  assert.equal(formatPattern('pl', pl, { count: 2 }), 'few')
  assert.equal(formatPattern('pl', pl, { count: 5 }), 'many')
  assert.equal(formatPattern('pl', { other: '{count}' }, { count: 2 }), '2')
  assert.equal(formatPattern('pt-BR', { zero: 'zero', one: 'one', other: 'other' }, { count: 0 }), 'zero')
  assert.equal(formatPattern('pt-BR', { one: 'one', other: 'other' }, { count: 0 }), 'one')
  assert.throws(() => formatPattern('en', en), /numeric count/)
  assert.throws(() => formatPattern('en', '{name}'), /name/)
})

test('translated asset counts use each language’s word order', async () => {
  const { formatPattern } = await load('format')
  const { en } = await load('en')
  const { es } = await load('es')
  const { ja } = await load('ja')
  const { de } = await load('de')
  const { ko } = await load('ko')
  assert.equal(formatPattern('en', en.assetCount, { count: 0 }), '0 assets')
  assert.equal(formatPattern('es', es.assetCount, { count: 1 }), '1 elemento')
  assert.equal(formatPattern('es', es.assetCount, { count: 2 }), '2 elementos')
  assert.equal(formatPattern('ja', ja.assetCount, { count: 2 }), '2件')
  assert.equal(formatPattern('de', de.assetCount, { count: 1 }), '1 Element')
  assert.equal(formatPattern('de', de.assetCount, { count: 2 }), '2 Elemente')
  assert.equal(formatPattern('ko', ko.assetCount, { count: 2 }), '2개 항목')
})

test('new catalogs use locale-specific plural forms and formatting', async () => {
  const { formatPattern } = await load('format')
  const { ru } = await load('ru')
  const { fr } = await load('fr')
  const { pt_BR } = await load('pt-BR')
  const { hi } = await load('hi')
  const { id } = await load('id')
  const { zh_CN } = await load('zh-CN')
  const { zh_TW } = await load('zh-TW')
  for (const [count, expected] of [[0, '0 элементов'], [1, '1 элемент'], [2, '2 элемента'], [5, '5 элементов'], [21, '21 элемент']]) {
    assert.equal(formatPattern('ru', ru.assetCount, { count }), expected)
  }
  assert.equal(formatPattern('fr', fr.assetCount, { count: 1 }), '1 élément')
  assert.equal(formatPattern('fr', fr.assetCount, { count: 2 }), '2 éléments')
  assert.equal(formatPattern('pt-BR', pt_BR.assetCount, { count: 1 }), '1 item')
  assert.equal(formatPattern('pt-BR', pt_BR.assetCount, { count: 0 }), '0 itens')
  assert.equal(formatPattern('pt-BR', pt_BR.assetCount, { count: 2 }), '2 itens')
  assert.equal(formatPattern('hi', hi.downloadFiles, { count: 1 }), '1 फ़ाइल डाउनलोड करें')
  assert.equal(formatPattern('hi', hi.downloadFiles, { count: 0 }), '0 फ़ाइलें डाउनलोड करें')
  assert.equal(formatPattern('hi', hi.downloadFiles, { count: 2 }), '2 फ़ाइलें डाउनलोड करें')
  assert.equal(formatPattern('hi', hi.assetCount, { count: 123456 }), '1,23,456 आइटम')
  assert.equal(formatPattern('id', id.assetCount, { count: 12345 }), '12.345 item')
  assert.equal(formatPattern('zh-CN', zh_CN.assetCount, { count: 2 }), '2 个项目')
  assert.equal(formatPattern('zh-TW', zh_TW.assetCount, { count: 2 }), '2 個項目')
  assert.equal(formatPattern('fr', '{value}', { value: 0.4 }), '0,4')
  assert.equal(formatPattern('pt-BR', '{value}', { value: 0.4 }), '0,4')
})

test('catalogs contain the same keys and interpolation parameters', async () => {
  const files = await readdir(new URL('../src/i18n/', import.meta.url))
  const locales = files.filter((file) => /^[a-z]{2,3}(?:-[a-zA-Z0-9]+)*\.ts$/.test(file)).map((file) => file.slice(0, -3))
  assert.ok(locales.includes('en'))
  const catalogs = await Promise.all(['en', ...locales.filter((locale) => locale !== 'en')].map(async (lang) => (await load(lang))[lang.replaceAll('-', '_')]))
  const variants = (message) => typeof message === 'string' ? [message] : Object.values(message)
  const placeholders = (message) => [...new Set([...message.matchAll(/\{(\w+)\}/g)].map((m) => m[1]))].sort()
  const reference = catalogs[0]
  for (const catalog of catalogs.slice(1)) {
    assert.deepEqual(Object.keys(catalog).sort(), Object.keys(reference).sort())
    for (const key of Object.keys(reference)) {
      const expected = placeholders(variants(reference[key])[0])
      for (const text of variants(catalog[key])) assert.deepEqual(placeholders(text), expected, key)
    }
  }
})
