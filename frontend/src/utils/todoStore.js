import { reactive } from 'vue'

export const DEFAULT_TODO_LIST_ID = 'todo'

function storageKey(userKey) {
  return `oj_problem_lists_v1_${userKey || 'guest'}`
}

function makeDefaultState() {
  return [
    {
      id: DEFAULT_TODO_LIST_ID,
      name: '待做题单',
      builtin: true,
      items: [],
    },
  ]
}

function normalizeLists(raw) {
  if (!Array.isArray(raw) || raw.length === 0) return makeDefaultState()
  const lists = raw
    .filter((l) => l && typeof l.id === 'string' && typeof l.name === 'string')
    .map((l) => ({
      id: l.id,
      name: l.name.trim() || '未命名题单',
      builtin: l.id === DEFAULT_TODO_LIST_ID || Boolean(l.builtin),
      items: Array.isArray(l.items)
        ? l.items
          .filter((it) => it && Number(it.problemId) > 0)
          .map((it) => ({
            problemId: Number(it.problemId),
            note: String(it.note || ''),
            addedAt: String(it.addedAt || new Date().toISOString()),
          }))
        : [],
    }))
  if (!lists.some((l) => l.id === DEFAULT_TODO_LIST_ID)) {
    lists.unshift(...makeDefaultState())
  }
  return lists
}

function readFromStorage(userKey) {
  if (typeof localStorage === 'undefined') return makeDefaultState()
  try {
    const raw = localStorage.getItem(storageKey(userKey))
    if (!raw) return makeDefaultState()
    return normalizeLists(JSON.parse(raw))
  } catch {
    return makeDefaultState()
  }
}

export const todoState = reactive({
  userKey: 'guest',
  lists: readFromStorage('guest'),
})

function persist() {
  if (typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(storageKey(todoState.userKey), JSON.stringify(todoState.lists))
  } catch {
    // ignore storage quota errors
  }
}

function getList(listId) {
  return todoState.lists.find((l) => l.id === listId) || null
}

export function setTodoStoreUser(username) {
  const nextKey = username ? String(username) : 'guest'
  if (todoState.userKey === nextKey) return
  todoState.userKey = nextKey
  todoState.lists = readFromStorage(nextKey)
}

export function getDefaultTodoCount() {
  const def = getList(DEFAULT_TODO_LIST_ID)
  return def ? def.items.length : 0
}

export function isProblemInList(listId, problemId) {
  const list = getList(listId)
  if (!list) return false
  const pid = Number(problemId)
  return list.items.some((it) => it.problemId === pid)
}

export function isInDefaultTodo(problemId) {
  return isProblemInList(DEFAULT_TODO_LIST_ID, problemId)
}

export function addProblemToList(listId, problemId) {
  const list = getList(listId)
  const pid = Number(problemId)
  if (!list || !pid) return false
  if (list.items.some((it) => it.problemId === pid)) return false
  list.items.push({ problemId: pid, note: '', addedAt: new Date().toISOString() })
  persist()
  return true
}

export function removeProblemFromList(listId, problemId) {
  const list = getList(listId)
  if (!list) return false
  const pid = Number(problemId)
  const idx = list.items.findIndex((it) => it.problemId === pid)
  if (idx === -1) return false
  list.items.splice(idx, 1)
  persist()
  return true
}

export function toggleDefaultTodo(problemId) {
  if (isInDefaultTodo(problemId)) {
    removeProblemFromList(DEFAULT_TODO_LIST_ID, problemId)
    return false
  }
  addProblemToList(DEFAULT_TODO_LIST_ID, problemId)
  return true
}

export function toggleProblemInList(listId, problemId) {
  if (isProblemInList(listId, problemId)) {
    removeProblemFromList(listId, problemId)
    return false
  }
  addProblemToList(listId, problemId)
  return true
}

export function moveProblemInList(listId, index, delta) {
  const list = getList(listId)
  if (!list) return
  const target = index + delta
  if (index < 0 || index >= list.items.length || target < 0 || target >= list.items.length) return
  const [moved] = list.items.splice(index, 1)
  list.items.splice(target, 0, moved)
  persist()
}

export function updateItemNote(listId, problemId, note) {
  const list = getList(listId)
  if (!list) return
  const pid = Number(problemId)
  const item = list.items.find((it) => it.problemId === pid)
  if (!item) return
  item.note = String(note ?? '')
  persist()
}

export function createList(name) {
  const trimmed = String(name || '').trim()
  if (!trimmed) return null
  const id = `list_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`
  const created = { id, name: trimmed, builtin: false, items: [] }
  todoState.lists.push(created)
  persist()
  return created
}

export function renameList(listId, name) {
  const list = getList(listId)
  const trimmed = String(name || '').trim()
  if (!list || list.builtin || !trimmed) return false
  list.name = trimmed
  persist()
  return true
}

export function deleteList(listId) {
  const idx = todoState.lists.findIndex((l) => l.id === listId)
  if (idx === -1 || todoState.lists[idx].builtin) return false
  todoState.lists.splice(idx, 1)
  persist()
  return true
}

export function addMultipleToList(listId, problemIds) {
  const list = getList(listId)
  if (!list) return 0
  const existing = new Set(list.items.map((it) => it.problemId))
  let added = 0
  for (const rawId of problemIds || []) {
    const pid = Number(rawId)
    if (!pid || existing.has(pid)) continue
    list.items.push({ problemId: pid, note: '', addedAt: new Date().toISOString() })
    existing.add(pid)
    added += 1
  }
  if (added > 0) persist()
  return added
}

export function removeCompletedFromList(listId, solvedSet) {
  const list = getList(listId)
  if (!list || !solvedSet) return 0
  const before = list.items.length
  list.items = list.items.filter((it) => !solvedSet.has(String(it.problemId)))
  const removed = before - list.items.length
  if (removed > 0) persist()
  return removed
}

export function exportListsJson() {
  return JSON.stringify(todoState.lists, null, 2)
}

export function importListsJson(text) {
  const parsed = JSON.parse(text)
  const normalized = normalizeLists(parsed)
  todoState.lists = normalized
  persist()
  return normalized.length
}
