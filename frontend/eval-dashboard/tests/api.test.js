import assert from 'node:assert/strict'
import { afterEach, mock, test } from 'node:test'
import { getRuns, submitRun } from '../src/services/api.js'

afterEach(() => mock.restoreAll())

test('API errors include the message inside FastAPI detail', async () => {
  mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({
    detail: { message: 'Wait for the evaluation to finish' },
  }), { status: 409 }))
  await assert.rejects(getRuns('token'), (error) => {
    assert.equal(error.status, 409)
    assert.equal(error.message, 'Wait for the evaluation to finish')
    return true
  })
})

test('API errors preserve string and validation details', async () => {
  mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({
    detail: 'Unable to queue evaluation. Please retry.',
  }), { status: 503 }))
  await assert.rejects(getRuns('token'), /Unable to queue evaluation/)
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({
    detail: [{ msg: 'Run inputs cannot be null or blank' }],
  }), { status: 422 }))
  await assert.rejects(getRuns('token'), /cannot be null or blank/)
})

test('new runs send the model name supplied by the user and a request timeout', async () => {
  mock.method(globalThis, 'fetch', async (_url, options) => {
    assert.equal(JSON.parse(options.body).model_name, 'my-local-model')
    assert.ok(options.signal instanceof AbortSignal)
    return new Response(JSON.stringify({ id: 12 }))
  })
  assert.deepEqual(await submitRun('token', 'Prompt', 'Output', 'my-local-model'), { id: 12 })
})
