import { reactive } from 'vue'

export const hot100State = reactive({
  loaded: false,
  loading: false,
  error: '',
  title: 'LeetCode Hot 100',
  categories: [],
  items: [],
})

let loadPromise = null

export function normalizeTitle(title) {
  return String(title || '')
    .trim()
    .toLowerCase()
    .replace(/\s+/g, ' ')
}

export async function ensureHot100ManifestLoaded() {
  if (hot100State.loaded) return hot100State
  if (loadPromise) return loadPromise

  hot100State.loading = true
  hot100State.error = ''
  loadPromise = (async () => {
    try {
      const resp = await fetch('/data/hot100-manifest.json')
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      hot100State.title = data.title || 'LeetCode Hot 100'
      hot100State.categories = Array.isArray(data.categories) ? data.categories : []
      hot100State.items = Array.isArray(data.items) ? data.items : []
      hot100State.loaded = true
    } catch (err) {
      hot100State.error = err.message || '加载 Hot 100 清单失败'
      loadPromise = null
    } finally {
      hot100State.loading = false
    }
    return hot100State
  })()
  return loadPromise
}

/**
 * Match a Hot 100 manifest entry to a live OJ problem regardless of DB auto-increment ID.
 */
export function findLiveProblemForHot100Item(item, liveProblems) {
  if (!item || !Array.isArray(liveProblems)) return null
  const targetNorm = normalizeTitle(item.title)
  const exact = liveProblems.find((p) => normalizeTitle(p.title) === targetNorm)
  if (exact) return exact

  const keywords = Array.isArray(item.keywords) ? item.keywords : []
  if (keywords.length > 0) {
    // Prefer matching longer / more specific keywords first so "3sum" or "linked list cycle ii" match cleanly
    const byKw = liveProblems.find((p) => {
      const t = normalizeTitle(p.title)
      return keywords.some((kw) => {
        const k = String(kw || '').trim().toLowerCase()
        if (!k) return false
        return t === k || t.includes(k)
      })
    })
    if (byKw) return byKw
  }
  return null
}

/**
 * Return the Hot 100 category name for a given live problem, or '' if not part of Hot 100.
 */
export function getCategoryForProblem(problem) {
  if (!problem || !hot100State.loaded) return ''
  const norm = normalizeTitle(problem.title)
  const exact = hot100State.items.find((it) => normalizeTitle(it.title) === norm)
  if (exact) return exact.category

  // Check longer keywords first to avoid "环形链表" shadowing "环形链表 ii"
  const sorted = [...hot100State.items].sort((a, b) => {
    const la = Math.max(...(a.keywords || []).map((k) => k.length), 0)
    const lb = Math.max(...(b.keywords || []).map((k) => k.length), 0)
    return lb - la
  })
  for (const it of sorted) {
    const kws = it.keywords || []
    if (kws.some((kw) => kw && norm.includes(String(kw).toLowerCase()))) {
      return it.category
    }
  }
  return ''
}
