const TOKEN_KEY = 'oj_token'
const USER_KEY = 'oj_user'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function getSavedUser() {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function saveSession(token, user) {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(USER_KEY, JSON.stringify(user))
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}

export function newIdempotencyKey() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID()
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) }
  const token = getToken()
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }
  if (options.body && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json'
  }

  const resp = await fetch(`/api/v1${path}`, { ...options, headers })
  let payload
  try {
    payload = await resp.json()
  } catch {
    throw new Error(`HTTP ${resp.status}`)
  }

  if (!resp.ok || payload.code !== 0) {
    const err = new Error(payload.message || `Request failed (${resp.status})`)
    err.code = payload.code
    err.status = resp.status
    throw err
  }
  return payload.data
}

export async function login(username, password) {
  const data = await request('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  })
  saveSession(data.token, data.user)
  return data.user
}

export async function register(username, password) {
  return request('/auth/register', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  })
}

export async function fetchMe() {
  const user = await request('/auth/me')
  localStorage.setItem(USER_KEY, JSON.stringify(user))
  return user
}

export async function fetchProblemsPage({ page = 1, pageSize = 20, keyword = '', difficulty = '' } = {}) {
  const params = new URLSearchParams()
  params.set('page', String(page))
  params.set('page_size', String(pageSize))
  if (keyword && keyword.trim()) params.set('keyword', keyword.trim())
  if (difficulty && difficulty !== 'ALL') params.set('difficulty', difficulty)
  const data = await request(`/problems?${params.toString()}`)
  const items = data.items || []
  const total = data.total ?? items.length
  const resolvedPageSize = data.page_size ?? pageSize
  const totalPages = data.total_pages ?? (total > 0 ? Math.ceil(total / resolvedPageSize) : 0)
  return {
    items,
    total,
    page: data.page ?? page,
    page_size: resolvedPageSize,
    total_pages: totalPages,
  }
}

export async function fetchProblems({ keyword = '', difficulty = '' } = {}) {
  const first = await fetchProblemsPage({ page: 1, pageSize: 100, keyword, difficulty })
  const items = [...first.items]
  for (let p = 2; p <= first.total_pages; p += 1) {
    const next = await fetchProblemsPage({ page: p, pageSize: 100, keyword, difficulty })
    items.push(...next.items)
  }
  return items
}

export async function fetchProblem(id) {
  return request(`/problems/${id}`)
}

export async function fetchAdminProblem(id) {
  return request(`/problems/${id}/admin`)
}

export async function createProblem(payload) {
  return request('/problems', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateProblem(id, payload) {
  return request(`/problems/${id}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export async function submitCode(problemId, language, code) {
  return request('/submissions', {
    method: 'POST',
    headers: { 'Idempotency-Key': newIdempotencyKey() },
    body: JSON.stringify({ problem_id: Number(problemId), language, code }),
  })
}

export async function fetchSubmission(id) {
  return request(`/submissions/${id}`)
}

export async function fetchSubmissions(problemId, page = 1, pageSize = 20) {
  const params = new URLSearchParams()
  if (problemId) params.set('problem_id', String(problemId))
  params.set('page', String(page))
  params.set('page_size', String(pageSize))
  return request(`/submissions?${params.toString()}`)
}

export async function fetchAiModels() {
  return request('/ai/models')
}

/**
 * Streams POST /api/v1/ai/diagnose via fetch + ReadableStream.
 * Handles non-SSE JSON responses (50301 circuit open, 401/403/404/429) cleanly.
 */
export async function diagnoseStream(
  { submissionId, userQuestion, mode = 'fix', provider = '', history = [] },
  { onEvent, onHttpError, signal }
) {
  const headers = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const bodyPayload = {
    submission_id: Number(submissionId),
    user_question: userQuestion || '',
    mode,
    history,
    stream: true,
  }
  if (provider) {
    bodyPayload.provider = provider
  }

  const resp = await fetch('/api/v1/ai/diagnose', {
    method: 'POST',
    headers,
    body: JSON.stringify(bodyPayload),
    signal,
  })

  const ct = (resp.headers.get('content-type') || '').toLowerCase()
  if (!resp.ok || !ct.includes('text/event-stream')) {
    let errBody = { code: resp.status, message: `HTTP ${resp.status}` }
    try {
      errBody = await resp.json()
    } catch {
      // ignore non-JSON fallback
    }
    onHttpError({ status: resp.status, ...errBody })
    return
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() || ''

    for (const block of blocks) {
      if (!block.trim()) continue
      let eventType = 'message'
      const dataLines = []
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) {
          eventType = line.slice(6).trim()
        } else if (line.startsWith('data:')) {
          dataLines.push(line.slice(5).trim())
        }
      }
      if (dataLines.length === 0) continue
      const rawData = dataLines.join('\n')
      let parsed = rawData
      try {
        parsed = JSON.parse(rawData)
      } catch {
        // keep raw text if not JSON
      }
      onEvent(eventType, parsed)
    }
  }
}
