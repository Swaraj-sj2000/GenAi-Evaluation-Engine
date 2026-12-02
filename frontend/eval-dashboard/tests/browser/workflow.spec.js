import { test, expect } from '@playwright/test'

async function dashboard(page, { rejectCreate = false } = {}) {
  const runs = [
    { id: 1, prompt: 'First evaluation', model_output: 'Original output', model_name: 'local-model', experiment_id: 1, status: 'running', score: null },
    { id: 2, prompt: 'Second evaluation', model_output: 'Another output', model_name: 'other-model', experiment_id: 1, status: 'queued', score: null },
  ]
  let expired = false
  await page.addInitScript(() => localStorage.setItem('eval_engine_token', 'test-token'))
  await page.route('http://localhost/api/v1/**', async (route) => {
    const request = route.request()
    if (request.method() === 'OPTIONS') {
      await route.fulfill({ status: 204, headers: {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Headers': 'Authorization,Content-Type',
        'Access-Control-Allow-Methods': 'GET,POST,PATCH,DELETE',
      } })
      return
    }
    const reply = (body, status = 200) => route.fulfill({ status, json: body, headers: { 'Access-Control-Allow-Origin': '*' } })
    if (expired) return reply({ detail: 'Invalid or expired token' }, 401)
    if (request.url().includes('/auth/me')) return reply({ id: 1, username: 'alice' })
    if (request.method() === 'GET') return reply(runs)
    if (rejectCreate) return reply({ detail: { message: 'Service unavailable' } }, 503)
    const run = { ...request.postDataJSON(), id: 3, status: 'pending', score: null }
    runs.unshift(run)
    return reply(run, 201)
  })
  await page.goto('/')
  await expect(page.getByText('alice', { exact: true })).toBeVisible()
  await expect(page.getByRole('row', { name: /First evaluation/ })).toBeVisible()
  return { runs, expire: () => { expired = true } }
}

test('failed submission retains the draft and surfaces the backend message', async ({ page }) => {
  await dashboard(page, { rejectCreate: true })
  await page.getByLabel('Model name', { exact: true }).fill('my-model')
  await page.getByLabel('Prompt', { exact: true }).fill('Keep this prompt')
  await page.getByLabel('Model output', { exact: true }).fill('Keep this output')
  await page.getByRole('button', { name: 'Submit evaluation' }).click()
  await expect(page.getByText('Service unavailable', { exact: true })).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Prompt', exact: true })).toHaveValue('Keep this prompt')
  await expect(page.getByRole('textbox', { name: 'Model output', exact: true })).toHaveValue('Keep this output')
})

test('polling resumes after refresh, tracks both jobs, and preserves the selection', async ({ page }, testInfo) => {
  const { runs } = await dashboard(page)
  await page.getByRole('row', { name: /First evaluation/ }).click()
  const detail = page.locator('.run-detail')
  await expect(detail.getByRole('button', { name: 'Edit', exact: true })).toBeDisabled()
  await expect(detail.getByRole('button', { name: 'Evaluate', exact: true })).toBeDisabled()
  runs[0].status = 'completed'
  runs[1].status = 'failed'
  runs[1].failure_reason = 'Evaluation failed after retries.'
  await expect(page.getByRole('row', { name: /completed.*First evaluation/ })).toBeVisible({ timeout: 10000 })
  await expect(page.getByRole('row', { name: /failed.*Second evaluation/ })).toBeVisible()
  await expect(detail.getByRole('heading', { name: 'Run #1' })).toBeVisible()
  await expect(detail.getByRole('button', { name: 'Edit', exact: true })).toBeEnabled()
  await page.getByRole('row', { name: /Second evaluation/ }).click()
  await expect(detail.getByText('Evaluation failed after retries.', { exact: true })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('dashboard.png'), fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('expired credentials return to sign-in and clear persistent login', async ({ page }) => {
  const { expire } = await dashboard(page)
  expire()
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Sign In', exact: true })).toBeVisible()
  await expect(page.getByText('Your session has expired. Please sign in again.')).toBeVisible()
  expect(await page.evaluate(() => localStorage.getItem('eval_engine_token'))).toBeNull()
})
