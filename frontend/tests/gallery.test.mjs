import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { transformWithOxc } from 'vite'

const source = await readFile(new URL('../src/lib/gallery.ts', import.meta.url), 'utf8')
const { code, errors } = await transformWithOxc(source, 'gallery.ts')
assert.deepEqual(errors, [])
const { pruneDeletedAsset, setCachedRating } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)

const asset = (id, kind = 'image', children = [], parent = null) =>
  ({ id, kind, children, source_asset_id: parent })

test('bulk deletion removes selected roots beyond the first 30 without dropping survivors', () => {
  const cached = Array.from({ length: 60 }, (_, i) => asset(`root-${i + 30}`))
  const selected = ['root-32', 'root-61', 'root-89']
  const remaining = selected.reduce(pruneDeletedAsset, cached)
  assert.deepEqual(remaining.map((node) => node.id),
    cached.filter((node) => !selected.includes(node.id)).map((node) => node.id))
  assert.equal(cached.length, 60)
})

test('deleting an image removes its descendants from an older stack', () => {
  const cached = [asset('root', 'image', [
    asset('edit', 'image', [asset('video', 'video', [], 'edit')], 'root'),
    asset('keep', 'video', [], 'root'),
  ])]
  const [root] = pruneDeletedAsset(cached, 'edit')
  assert.deepEqual(root.children.map((node) => node.id), ['keep'])
  assert.equal(cached[0].children.length, 2)
})

test('deleting a video reattaches surviving children, including when both videos are selected', () => {
  const cached = [asset('root', 'image', [
    asset('video', 'video', [asset('child', 'video', [asset('keep', 'video', [], 'child')], 'video')], 'root'),
  ])]
  for (const ids of [['video', 'child'], ['child', 'video']]) {
    const [root] = ids.reduce(pruneDeletedAsset, cached)
    assert.deepEqual(root.children, [asset('keep', 'video', [], 'root')])
  }
})

test('rating changes update a cached nested asset without mutating the tree', () => {
  const cached = [asset('root', 'image', [asset('video', 'video', [], 'root')])]
  const rated = setCachedRating(cached, 'video', 1)
  assert.equal(rated[0].children[0].rating, 1)
  assert.equal(cached[0].children[0].rating, undefined)
})
