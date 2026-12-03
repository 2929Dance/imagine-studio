import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { transformWithOxc } from 'vite'

const source = await readFile(new URL('../src/lib/jobs.ts', import.meta.url), 'utf8')
const { code, errors } = await transformWithOxc(source, 'jobs.ts')
assert.deepEqual(errors, [])
const { awaitingResult, RESULT_WAIT_MS } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)

const finished = Date.parse('2026-12-03T07:30:00Z')
const job = { id: 'job', status: 'done', finished_at: new Date(finished).toISOString(),
  renders: [{ asset_ids: ['first', 'second'] }] }

test('a completed job waits only until a result is shown', () => {
  assert.equal(awaitingResult(job, new Set(), new Set(), finished), true)
  assert.equal(awaitingResult(job, new Set(['second']), new Set(), finished), false)
})

test('a shown or deleted result does not resurrect a finishing placeholder', () => {
  assert.equal(awaitingResult(job, new Set(), new Set(['job']), finished + 100), false)
})

test('an unseen result expires at the deadline', () => {
  assert.equal(awaitingResult(job, new Set(), new Set(), finished + RESULT_WAIT_MS - 1), true)
  assert.equal(awaitingResult(job, new Set(), new Set(), finished + RESULT_WAIT_MS), false)
})

test('active jobs and completions without results or a valid timestamp do not wait', () => {
  for (const change of [{ status: 'running' }, { renders: [] }, { finished_at: null }, { finished_at: 'invalid' }]) {
    assert.equal(awaitingResult({ ...job, ...change }, new Set(), new Set(), finished), false)
  }
})
