const BASE_URL = (import.meta.env?.VITE_API_BASE_URL || 'http://localhost/api/v1').replace(/\/$/, '')

async function parseResponse(response) {
  const text = await response.text()
  try {
    return text ? JSON.parse(text) : {}
  } catch {
    return { message: text || response.statusText }
  }
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, { ...options, signal: options.signal || AbortSignal.timeout(30000) })
  if (!response.ok) {
    const body = await parseResponse(response)
    const detail = body?.detail
    const message = body?.message || detail?.message ||
      (typeof detail === 'string' ? detail : null) ||
      (Array.isArray(detail) ? detail.map((item) => item.msg).join('; ') : null) ||
      body?.error || response.statusText || 'Request failed'
    const error = new Error(message)
    error.status = response.status
    if (response.status === 401 && options.headers?.Authorization && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('eval-engine:session-expired', {
        detail: { authorization: options.headers.Authorization },
      }))
    }
    throw error
  }
  return await parseResponse(response)
}

export function login(username, password) {
  return fetchJson(`${BASE_URL}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
}

export function register(username, password) {
  return fetchJson(`${BASE_URL}/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
}

export function getRuns(token, { skip = 0, limit = 100 } = {}) {
  const params = new URLSearchParams({ skip: String(skip), limit: String(limit) })
  return fetchJson(`${BASE_URL}/runs/?${params.toString()}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
}

export function submitRun(token, prompt, modelOutput, modelName) {
  return fetchJson(`${BASE_URL}/runs/`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      experiment_id: 1,
      prompt,
      model_output: modelOutput,
      model_name: modelName,
    }),
  })
}

export function triggerEval(token, runId) {
  return fetchJson(`${BASE_URL}/runs/${runId}/evaluate`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
  })
}

export function getRunById(token, runId) {
  return fetchJson(`${BASE_URL}/runs/${runId}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
}

export function deleteRun(token, runId) {
  return fetchJson(`${BASE_URL}/runs/${runId}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${token}` },
  })
}

export function updateRun(token, runId, updates) {
  return fetchJson(`${BASE_URL}/runs/${runId}`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(updates),
  })
}

export function logout(token) {
  return fetchJson(`${BASE_URL}/auth/logout`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
  })
}

export function getMe(token) {
  return fetchJson(`${BASE_URL}/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  })
}
