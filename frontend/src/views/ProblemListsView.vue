<template>
  <div class="lists-grid">
    <!-- 左侧：官方专题题单 + 个人题单 -->
    <aside class="card" style="padding:14px;display:flex;flex-direction:column;gap:12px">
      <!-- 官方专题 -->
      <div style="display:flex;flex-direction:column;gap:4px">
        <div class="side-section-title">官方专题题单</div>
        <button
          type="button"
          :class="['list-nav-item', activeListId === HOT100_VIEW_ID && 'list-nav-active']"
          @click="selectList(HOT100_VIEW_ID)"
        >
          <span class="list-nav-name">LeetCode Hot 100</span>
          <span class="list-count">{{ hot100State.items.length || 100 }}</span>
        </button>
      </div>

      <div style="border-top:1px solid var(--border);padding-top:10px;display:flex;flex-direction:column;gap:8px">
        <div style="display:flex;justify-content:space-between;align-items:center">
          <span class="side-section-title" style="margin:0">我的题单</span>
          <button type="button" class="btn btn-xs btn-primary" @click="showCreate = !showCreate">
            {{ showCreate ? '取消' : '+ 新建' }}
          </button>
        </div>

        <form v-if="showCreate" @submit.prevent="handleCreateList" style="display:flex;gap:6px">
          <input
            v-model="newListName"
            class="mini-input"
            placeholder="如：考前冲刺 / 错题本"
            maxlength="32"
          />
          <button type="submit" class="btn btn-sm btn-primary">创建</button>
        </form>

        <div style="display:flex;flex-direction:column;gap:4px">
          <button
            v-for="list in todoState.lists"
            :key="list.id"
            type="button"
            :class="['list-nav-item', activeListId === list.id && 'list-nav-active']"
            @click="selectList(list.id)"
          >
            <span class="list-nav-name">{{ list.name }}</span>
            <span class="list-count">{{ list.items.length }}</span>
          </button>
        </div>
      </div>

      <div style="border-top:1px solid var(--border);padding-top:10px;display:flex;gap:6px;flex-wrap:wrap">
        <button type="button" class="btn btn-sm" style="flex:1" @click="handleExport">导出 JSON</button>
        <button type="button" class="btn btn-sm" style="flex:1" @click="triggerImport">导入 JSON</button>
        <input ref="importInputRef" type="file" accept=".json" hidden @change="handleImport" />
      </div>
      <div style="font-size:11.5px;color:var(--muted);line-height:1.45">
        支持导出或导入 JSON 题单备份。
      </div>
    </aside>

    <!-- 右侧：官方 Hot 100 视图 -->
    <section v-if="activeListId === HOT100_VIEW_ID" class="card" style="display:flex;flex-direction:column;gap:14px">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <h2 style="margin:0;font-size:20px">LeetCode Hot 100</h2>
            <span class="badge" style="background:#dcfce7;color:#15803d">官方专题 · 17 大类</span>
          </div>
          <div style="font-size:13px;color:var(--muted);margin-top:3px">
            按算法专题整理的 100 道经典高频题
          </div>
        </div>
        <button type="button" class="btn btn-sm" @click="handleAddHot100CategoryToTodo">
          将该专题未通过题加入待做
        </button>
      </div>

      <div v-if="noticeMsg" class="alert-success">{{ noticeMsg }}</div>
      <div v-if="hot100State.error" class="alert-error">{{ hot100State.error }}</div>

      <div v-if="hot100ImportedCount < hot100TotalCount && hot100TotalCount > 0" class="alert-warn">
        当前题库已入库 <strong>{{ hot100ImportedCount }} / {{ hot100TotalCount }}</strong> 题。
        还有 <strong>{{ hot100TotalCount - hot100ImportedCount }}</strong> 题待导入
        <template v-if="isAdmin">
          — 请前往 <router-link to="/" style="font-weight:600">题库 → 批量导入</router-link> 点击「载入 LeetCode Hot 100（94 题）」一键补齐。
        </template>
        <template v-else>
          — 管理员登录后可在「题库 → 批量导入」一键补齐剩余题目。
        </template>
      </div>

      <!-- 总进度条 -->
      <div class="progress-box">
        <div style="display:flex;justify-content:space-between;font-size:13px;margin-bottom:6px;flex-wrap:wrap;gap:6px">
          <span>
            总进度：
            <strong v-if="currentUser">已通过 {{ hot100SolvedCount }} / {{ hot100TotalCount }} 题（{{ hot100Percent }}%）</strong>
            <strong v-else>共 {{ hot100TotalCount }} 题（登录后同步 AC 状态）</strong>
          </span>
          <span style="color:var(--muted)">题库已入库：{{ hot100ImportedCount }} / {{ hot100TotalCount }}</span>
        </div>
        <div class="progress-track">
          <div class="progress-fill ac" :style="{ width: `${hot100Percent}%` }"></div>
        </div>
      </div>

      <!-- 17 个专题分类标签 -->
      <div style="display:flex;gap:6px;flex-wrap:wrap">
        <button
          type="button"
          :class="['chip-btn', hot100Category === 'ALL' && 'chip-active']"
          @click="hot100Category = 'ALL'"
        >
          全部 ({{ hot100TotalCount }})
        </button>
        <button
          v-for="cat in hot100CategoryStats"
          :key="cat.name"
          type="button"
          :class="['chip-btn', hot100Category === cat.name && 'chip-active']"
          @click="hot100Category = cat.name"
        >
          {{ cat.name }}
          <span style="opacity:0.75">
            ({{ currentUser ? `${cat.solved}/` : '' }}{{ cat.total }})
          </span>
        </button>
      </div>

      <div v-if="loading || hot100State.loading" style="color:var(--muted);padding:16px 0">加载题单中...</div>
      <table v-else class="list-table">
        <thead>
          <tr>
            <th style="width:46px;text-align:center">待做</th>
            <th v-if="currentUser" style="width:46px;text-align:center">状态</th>
            <th style="width:66px">LC #</th>
            <th>题目名称</th>
            <th style="width:104px">专题</th>
            <th style="width:82px">难度</th>
            <th style="width:92px">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in filteredHot100Rows" :key="row.lc_id">
            <td style="text-align:center">
              <button
                v-if="row.liveProblem"
                type="button"
                :class="['star-btn', isInDefaultTodo(row.liveProblem.id) && 'star-active']"
                :title="isInDefaultTodo(row.liveProblem.id) ? '移出待做题单' : '加入待做题单'"
                @click="toggleDefaultTodo(row.liveProblem.id)"
              >
                {{ isInDefaultTodo(row.liveProblem.id) ? '★' : '☆' }}
              </button>
              <span v-else style="color:#cbd5e1">—</span>
            </td>
            <td v-if="currentUser" style="text-align:center">
              <span v-if="row.liveProblem && statusOf(row.liveProblem.id) === 'AC'" class="mark-ac">✓</span>
              <span v-else-if="row.liveProblem && statusOf(row.liveProblem.id) === 'ATTEMPTED'" class="mark-try">○</span>
              <span v-else class="mark-todo">—</span>
            </td>
            <td style="color:var(--muted);font-size:12.5px">LC {{ row.lc_id }}</td>
            <td style="font-weight:600">
              <router-link v-if="row.liveProblem" :to="`/problems/${row.liveProblem.id}`">
                {{ row.title }}
              </router-link>
              <span v-else style="color:var(--muted)">
                {{ row.title }}
                <span class="badge" style="background:#f1f5f9;color:#64748b;margin-left:6px">待导入</span>
              </span>
            </td>
            <td>
              <span class="badge" style="background:#f1f5f9;color:#334155">{{ row.category }}</span>
            </td>
            <td>
              <span :class="['badge', `badge-${(row.difficulty || 'Easy').toLowerCase()}`]">
                {{ row.difficulty }}
              </span>
            </td>
            <td>
              <router-link
                v-if="row.liveProblem"
                :to="`/problems/${row.liveProblem.id}`"
                class="btn btn-xs btn-primary"
                style="color:#fff"
              >
                去做题
              </router-link>
              <span v-else style="font-size:12px;color:var(--muted)">未入库</span>
            </td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 右侧：个人/默认待做题单详情 -->
    <section v-else class="card" style="display:flex;flex-direction:column;gap:14px">
      <div v-if="!activeList" style="color:var(--muted);padding:20px 0">请选择或创建一个题单</div>

      <template v-else>
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <template v-if="editingName">
              <input v-model="renameInput" class="mini-input" maxlength="32" @keyup.enter="confirmRename" />
              <button type="button" class="btn btn-sm btn-primary" @click="confirmRename">保存</button>
              <button type="button" class="btn btn-sm" @click="editingName = false">取消</button>
            </template>
            <template v-else>
              <h2 style="margin:0;font-size:20px">{{ activeList.name }}</h2>
              <span v-if="activeList.builtin" class="badge" style="background:#e0e7ff;color:#3730a3">默认</span>
              <template v-else>
                <button type="button" class="btn btn-sm" @click="startRename">重命名</button>
                <button type="button" class="btn btn-sm danger-btn" @click="handleDeleteList">删除</button>
              </template>
            </template>
          </div>

          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button type="button" class="btn btn-sm" @click="handleAddUnsolved">
              加入全部未通过题目
            </button>
            <button
              v-if="currentUser"
              type="button"
              class="btn btn-sm"
              :disabled="solvedInActiveCount === 0"
              @click="handleClearSolved"
            >
              清除已 AC 题目 ({{ solvedInActiveCount }})
            </button>
          </div>
        </div>

        <div v-if="noticeMsg" class="alert-success">{{ noticeMsg }}</div>
        <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>

        <!-- 进度条 -->
        <div class="progress-box">
          <div style="display:flex;justify-content:space-between;font-size:13px;margin-bottom:6px;flex-wrap:wrap;gap:6px">
            <span>
              完成进度：
              <strong v-if="currentUser">{{ solvedInActiveCount }} / {{ activeList.items.length }} 题（{{ activePercent }}%）</strong>
              <strong v-else>共 {{ activeList.items.length }} 题（登录后同步 AC 状态）</strong>
            </span>
            <span style="color:var(--muted)">
              <router-link to="/">去题库挑题 →</router-link>
            </span>
          </div>
          <div class="progress-track">
            <div class="progress-fill ac" :style="{ width: `${activePercent}%` }"></div>
          </div>
        </div>

        <div v-if="loading" style="color:var(--muted);padding:16px 0">加载题库信息中...</div>
        <div v-else-if="activeList.items.length === 0" class="empty-box">
          当前题单还没有题目。<br />
          可以在 <router-link to="/">题库列表</router-link> 或 <strong>LeetCode Hot 100</strong> 点每行前面的 <strong>☆</strong> 加入，或点击上方「加入全部未通过题目」。
        </div>
        <table v-else class="list-table">
          <thead>
            <tr>
              <th v-if="currentUser" style="width:48px;text-align:center">状态</th>
              <th style="width:60px">ID</th>
              <th>题目名称</th>
              <th style="width:86px">难度</th>
              <th style="width:200px">个人备注</th>
              <th style="width:170px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(item, idx) in activeList.items" :key="item.problemId">
              <td v-if="currentUser" style="text-align:center">
                <span v-if="statusOf(item.problemId) === 'AC'" class="mark-ac" title="已通过">✓</span>
                <span v-else-if="statusOf(item.problemId) === 'ATTEMPTED'" class="mark-try" title="尝试中">○</span>
                <span v-else class="mark-todo" title="未做">—</span>
              </td>
              <td>#{{ item.problemId }}</td>
              <td style="font-weight:600">
                <router-link :to="`/problems/${item.problemId}`">
                  {{ problemTitle(item.problemId) }}
                </router-link>
              </td>
              <td>
                <span
                  v-if="problemMap[item.problemId]"
                  :class="['badge', `badge-${(problemMap[item.problemId].difficulty || 'Easy').toLowerCase()}`]"
                >
                  {{ problemMap[item.problemId].difficulty }}
                </span>
                <span v-else style="color:var(--muted);font-size:12px">—</span>
              </td>
              <td>
                <input
                  :value="item.note"
                  class="note-input"
                  placeholder="记个提示或错因..."
                  @change="updateItemNote(activeList.id, item.problemId, $event.target.value)"
                />
              </td>
              <td>
                <div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap">
                  <button
                    type="button"
                    class="btn btn-xs"
                    title="上移"
                    :disabled="idx === 0"
                    @click="moveProblemInList(activeList.id, idx, -1)"
                  >↑</button>
                  <button
                    type="button"
                    class="btn btn-xs"
                    title="下移"
                    :disabled="idx === activeList.items.length - 1"
                    @click="moveProblemInList(activeList.id, idx, 1)"
                  >↓</button>
                  <router-link :to="`/problems/${item.problemId}`" class="btn btn-xs btn-primary" style="color:#fff">
                    去做题
                  </router-link>
                  <button
                    type="button"
                    class="btn btn-xs danger-btn"
                    @click="removeProblemFromList(activeList.id, item.problemId)"
                  >移出</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </template>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { fetchProblems, fetchSubmissions } from '../api/client'
import {
  ensureHot100ManifestLoaded,
  findLiveProblemForHot100Item,
  hot100State,
} from '../utils/hot100Store'
import {
  addMultipleToList,
  createList,
  DEFAULT_TODO_LIST_ID,
  deleteList,
  exportListsJson,
  importListsJson,
  isInDefaultTodo,
  moveProblemInList,
  removeCompletedFromList,
  removeProblemFromList,
  renameList,
  todoState,
  toggleDefaultTodo,
  updateItemNote,
} from '../utils/todoStore'

const HOT100_VIEW_ID = '__hot100__'

const props = defineProps({
  currentUser: { type: Object, default: null },
})

const problems = ref([])
const solvedMap = ref({})
const loading = ref(true)
const errorMsg = ref('')
const noticeMsg = ref('')

const activeListId = ref(HOT100_VIEW_ID)
const hot100Category = ref('ALL')
const showCreate = ref(false)
const newListName = ref('')
const editingName = ref(false)
const renameInput = ref('')
const importInputRef = ref(null)

const isAdmin = computed(() => Boolean(props.currentUser && props.currentUser.role === 'admin'))

const problemMap = computed(() => {
  const m = {}
  for (const p of problems.value) m[p.id] = p
  return m
})

const activeList = computed(() =>
  todoState.lists.find((l) => l.id === activeListId.value) || todoState.lists[0] || null
)

function statusOf(problemId) {
  return solvedMap.value[String(problemId)] || 'TODO'
}

function problemTitle(problemId) {
  return problemMap.value[problemId]?.title || `题目 #${problemId}（未在当前题库中）`
}

// Hot 100 enriched rows
const hot100Rows = computed(() =>
  hot100State.items.map((item) => ({
    ...item,
    liveProblem: findLiveProblemForHot100Item(item, problems.value),
  }))
)

const hot100TotalCount = computed(() => hot100Rows.value.length)
const hot100ImportedCount = computed(() => hot100Rows.value.filter((r) => r.liveProblem).length)
const hot100SolvedCount = computed(() => {
  if (!props.currentUser) return 0
  return hot100Rows.value.filter((r) => r.liveProblem && statusOf(r.liveProblem.id) === 'AC').length
})
const hot100Percent = computed(() => {
  if (!props.currentUser || hot100TotalCount.value === 0) return 0
  return Math.round((hot100SolvedCount.value / hot100TotalCount.value) * 100)
})

const hot100CategoryStats = computed(() => {
  return hot100State.categories.map((name) => {
    const group = hot100Rows.value.filter((r) => r.category === name)
    const solved = props.currentUser
      ? group.filter((r) => r.liveProblem && statusOf(r.liveProblem.id) === 'AC').length
      : 0
    return { name, total: group.length, solved }
  })
})

const filteredHot100Rows = computed(() => {
  if (hot100Category.value === 'ALL') return hot100Rows.value
  return hot100Rows.value.filter((r) => r.category === hot100Category.value)
})

const solvedInActiveCount = computed(() => {
  if (!activeList.value || !props.currentUser) return 0
  return activeList.value.items.filter((it) => statusOf(it.problemId) === 'AC').length
})

const activePercent = computed(() => {
  if (!activeList.value || activeList.value.items.length === 0 || !props.currentUser) return 0
  return Math.round((solvedInActiveCount.value / activeList.value.items.length) * 100)
})

function flashNotice(msg) {
  noticeMsg.value = msg
  setTimeout(() => {
    if (noticeMsg.value === msg) noticeMsg.value = ''
  }, 4000)
}

function selectList(id) {
  activeListId.value = id
  editingName.value = false
  noticeMsg.value = ''
}

function handleAddHot100CategoryToTodo() {
  const candidates = filteredHot100Rows.value
    .filter((r) => r.liveProblem && (!props.currentUser || statusOf(r.liveProblem.id) !== 'AC'))
    .map((r) => r.liveProblem.id)
  if (candidates.length === 0) {
    flashNotice('当前专题下没有可加入的已入库未通过题目')
    return
  }
  const added = addMultipleToList(DEFAULT_TODO_LIST_ID, candidates)
  flashNotice(added > 0 ? `已将 ${added} 道题加入「待做题单」` : '这些题目已在「待做题单」中')
}

function handleCreateList() {
  const created = createList(newListName.value)
  if (!created) return
  newListName.value = ''
  showCreate.value = false
  activeListId.value = created.id
  flashNotice(`已创建题单「${created.name}」`)
}

function startRename() {
  if (!activeList.value || activeList.value.builtin) return
  renameInput.value = activeList.value.name
  editingName.value = true
}

function confirmRename() {
  if (!activeList.value) return
  if (renameList(activeList.value.id, renameInput.value)) {
    editingName.value = false
    flashNotice('已更新题单名称')
  }
}

function handleDeleteList() {
  if (!activeList.value || activeList.value.builtin) return
  const name = activeList.value.name
  if (deleteList(activeList.value.id)) {
    activeListId.value = DEFAULT_TODO_LIST_ID
    flashNotice(`已删除题单「${name}」`)
  }
}

function handleAddUnsolved() {
  if (!activeList.value) return
  const candidates = problems.value
    .filter((p) => !props.currentUser || statusOf(p.id) !== 'AC')
    .map((p) => p.id)
  const added = addMultipleToList(activeList.value.id, candidates)
  flashNotice(added > 0 ? `已加入 ${added} 道未通过题目` : '题库中所有未通过题目已在当前题单中')
}

function handleClearSolved() {
  if (!activeList.value) return
  const solvedSet = new Set(
    Object.entries(solvedMap.value)
      .filter(([, st]) => st === 'AC')
      .map(([id]) => id)
  )
  const removed = removeCompletedFromList(activeList.value.id, solvedSet)
  flashNotice(removed > 0 ? `已清除 ${removed} 道已 AC 题目` : '当前题单中没有已 AC 题目')
}

function handleExport() {
  const blob = new Blob([exportListsJson()], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `oj-lists-${todoState.userKey}.json`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
  flashNotice('已导出题单 JSON')
}

function triggerImport() {
  importInputRef.value?.click()
}

async function handleImport(e) {
  const file = e.target.files?.[0]
  e.target.value = ''
  if (!file) return
  errorMsg.value = ''
  try {
    const count = importListsJson(await file.text())
    activeListId.value = DEFAULT_TODO_LIST_ID
    flashNotice(`导入成功，当前共 ${count} 个题单`)
  } catch (err) {
    errorMsg.value = `导入题单失败: ${err.message}`
  }
}

async function loadSolvedStatus() {
  if (!props.currentUser) {
    solvedMap.value = {}
    return
  }
  try {
    const res = await fetchSubmissions(null, 1, 100)
    const map = {}
    for (const item of res.items || []) {
      const key = String(item.problem_id)
      if (item.status === 'AC') map[key] = 'AC'
      else if (map[key] !== 'AC') map[key] = 'ATTEMPTED'
    }
    solvedMap.value = map
  } catch {
    // ignore transient errors
  }
}

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [probList] = await Promise.all([
      fetchProblems(),
      ensureHot100ManifestLoaded(),
    ])
    problems.value = probList
    await loadSolvedStatus()
  } catch (err) {
    errorMsg.value = err.message || '加载题库失败'
  } finally {
    loading.value = false
  }
}

watch(() => props.currentUser, (u) => {
  if (u) loadSolvedStatus()
  else solvedMap.value = {}
})

watch(() => todoState.lists, (lists) => {
  if (activeListId.value !== HOT100_VIEW_ID && !lists.some((l) => l.id === activeListId.value)) {
    activeListId.value = DEFAULT_TODO_LIST_ID
  }
})

onMounted(load)
</script>

<style scoped>
.lists-grid {
  display: grid;
  grid-template-columns: 250px 1fr;
  gap: 16px;
  align-items: start;
}
@media (max-width: 820px) {
  .lists-grid { grid-template-columns: 1fr; }
}
.side-section-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--muted);
  text-transform: uppercase;
  letter-spacing: 0.03em;
  margin-bottom: 2px;
}
.list-nav-item {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border: 1px solid transparent;
  background: transparent;
  padding: 8px 10px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13.5px;
  color: var(--text);
  text-align: left;
}
.list-nav-item:hover {
  background: #f1f5f9;
}
.list-nav-active {
  background: #eff6ff;
  border-color: #bfdbfe;
  color: var(--primary);
  font-weight: 600;
}
.list-nav-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.list-count {
  font-size: 12px;
  background: #e2e8f0;
  color: #334155;
  padding: 1px 7px;
  border-radius: 999px;
}
.list-nav-active .list-count {
  background: #dbeafe;
  color: var(--primary);
}
.mini-input {
  flex: 1;
  min-width: 0;
  padding: 5px 8px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13px;
}
.progress-box {
  background: #f8fafc;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
}
.chip-btn {
  border: 1px solid var(--border);
  background: #f8fafc;
  color: #334155;
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}
.chip-btn:hover {
  background: #e2e8f0;
}
.chip-active {
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
  font-weight: 600;
}
.chip-active:hover {
  background: var(--primary-hover);
}
.empty-box {
  border: 1px dashed var(--border);
  border-radius: 8px;
  padding: 28px 16px;
  text-align: center;
  color: var(--muted);
  font-size: 13.5px;
  line-height: 1.8;
}
.list-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13.5px;
}
.list-table th {
  text-align: left;
  padding: 9px 7px;
  border-bottom: 2px solid var(--border);
  color: var(--muted);
}
.list-table td {
  padding: 10px 7px;
  border-bottom: 1px solid var(--border);
}
.note-input {
  width: 100%;
  padding: 5px 8px;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 12.5px;
}
.note-input:focus {
  outline: none;
  border-color: var(--primary);
}
.btn-sm {
  padding: 4px 10px;
  font-size: 12px;
}
.btn-xs {
  padding: 3px 8px;
  font-size: 12px;
}
.danger-btn {
  color: #dc2626;
}
.danger-btn:hover {
  background: #fef2f2;
  border-color: #fecaca;
}
.mark-ac {
  color: var(--ac);
  font-weight: 800;
  font-size: 15px;
}
.mark-try {
  color: var(--tle);
  font-weight: 700;
  font-size: 14px;
}
.mark-todo {
  color: #cbd5e1;
}
.star-btn {
  background: none;
  border: none;
  font-size: 17px;
  cursor: pointer;
  color: #cbd5e1;
  padding: 0 2px;
  line-height: 1;
}
.star-btn:hover {
  color: #f59e0b;
}
.star-active {
  color: #d97706;
}
</style>
