<template>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;gap:12px;flex-wrap:wrap">
      <div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          <h2 style="margin:0;font-size:20px">算法题库</h2>
          <span class="badge" style="background:#e0e7ff;color:#3730a3">共 {{ problems.length }} 题</span>
          <span v-if="currentUser" class="badge" style="background:#dcfce7;color:#15803d">
            已通过 {{ solvedCount }} / {{ problems.length }} 题
          </span>
        </div>
      </div>

      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <template v-if="isAdmin">
          <button class="btn" @click="showBatch = true">批量导入</button>
          <button class="btn btn-primary" @click="showCreate = true">+ 新建题目</button>
        </template>
        <button class="btn" @click="load">刷新</button>
      </div>
    </div>

    <div v-if="successMsg" class="alert-success" style="margin-bottom:12px">{{ successMsg }}</div>

    <!-- 搜索、难度与完成状态筛选 -->
    <div style="display:flex;gap:10px;align-items:center;margin-bottom:14px;flex-wrap:wrap">
      <input
        v-model="keyword"
        class="filter-input"
        placeholder="搜索题号或题目名称..."
      />
      <div style="display:flex;gap:6px;flex-wrap:wrap">
        <button
          v-for="diff in difficulties"
          :key="diff.value"
          type="button"
          :class="['btn', 'btn-filter', selectedDifficulty === diff.value && 'btn-filter-active']"
          @click="selectedDifficulty = diff.value"
        >
          {{ diff.label }}
        </button>
      </div>
      <select v-if="hot100State.categories.length > 0" v-model="selectedCategory" class="status-select">
        <option value="ALL">全部专题</option>
        <option value="HOT100">Hot 100 全部</option>
        <option v-for="cat in hot100State.categories" :key="cat" :value="cat">
          {{ cat }}
        </option>
      </select>
      <select v-if="currentUser" v-model="selectedStatus" class="status-select">
        <option value="ALL">全部状态</option>
        <option value="AC">已通过</option>
        <option value="ATTEMPTED">尝试中</option>
        <option value="TODO">未做</option>
      </select>
      <button
        type="button"
        :class="['btn', 'btn-filter', onlyTodo && 'btn-todo-active']"
        @click="onlyTodo = !onlyTodo"
      >
        {{ onlyTodo ? '★ 只看待做' : '☆ 只看待做' }}
      </button>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-else-if="loading" style="color:var(--muted);padding:20px 0">加载题目列表中...</div>
    <div v-else-if="filteredProblems.length === 0" style="color:var(--muted);padding:20px 0">
      未找到符合筛选条件的题目
    </div>
    <table v-else style="width:100%;border-collapse:collapse;font-size:14px">
      <thead>
        <tr style="border-bottom:2px solid var(--border);text-align:left;color:var(--muted)">
          <th style="padding:10px 6px;width:48px;text-align:center">待做</th>
          <th v-if="currentUser" style="padding:10px 8px;width:54px;text-align:center">状态</th>
          <th style="padding:10px 8px;width:72px">ID</th>
          <th style="padding:10px 8px">题目名称</th>
          <th style="padding:10px 8px;width:100px">难度</th>
          <th style="padding:10px 8px;width:110px">时间限制</th>
          <th style="padding:10px 8px;width:110px">内存限制</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="p in pagedProblems" :key="p.id" style="border-bottom:1px solid var(--border)">
          <td style="padding:12px 6px;text-align:center">
            <button
              type="button"
              :class="['star-btn', isInDefaultTodo(p.id) && 'star-active']"
              :title="isInDefaultTodo(p.id) ? '移出待做题单' : '加入待做题单'"
              @click="toggleDefaultTodo(p.id)"
            >
              {{ isInDefaultTodo(p.id) ? '★' : '☆' }}
            </button>
          </td>
          <td v-if="currentUser" style="padding:12px 8px;text-align:center">
            <span v-if="statusOf(p.id) === 'AC'" class="mark-ac" title="已通过">✓</span>
            <span v-else-if="statusOf(p.id) === 'ATTEMPTED'" class="mark-try" title="尝试中">○</span>
            <span v-else class="mark-todo" title="未做">—</span>
          </td>
          <td style="padding:12px 8px">#{{ p.id }}</td>
          <td style="padding:12px 8px;font-weight:600">
            <router-link :to="`/problems/${p.id}`">{{ p.title }}</router-link>
          </td>
          <td style="padding:12px 8px">
            <span :class="['badge', `badge-${(p.difficulty || 'Easy').toLowerCase()}`]">
              {{ p.difficulty }}
            </span>
          </td>
          <td style="padding:12px 8px">{{ p.time_limit_ms }} ms</td>
          <td style="padding:12px 8px">{{ p.memory_limit_mb }} MB</td>
        </tr>
      </tbody>
    </table>

    <!-- 分页栏 -->
    <div
      v-if="filteredProblems.length > 0"
      style="display:flex;justify-content:space-between;align-items:center;margin-top:14px;gap:10px;flex-wrap:wrap;font-size:13px"
    >
      <div style="display:flex;align-items:center;gap:8px;color:var(--muted)">
        <span>共 {{ filteredProblems.length }} 题</span>
        <select v-model.number="pageSize" class="status-select" style="padding:3px 8px;font-size:12.5px">
          <option :value="20">每页 20 题</option>
          <option :value="50">每页 50 题</option>
          <option :value="9999">显示全部</option>
        </select>
      </div>
      <div v-if="totalPages > 1" style="display:flex;align-items:center;gap:8px">
        <button type="button" class="btn btn-sm" :disabled="currentPage <= 1" @click="currentPage -= 1">
          上一页
        </button>
        <span>第 {{ currentPage }} / {{ totalPages }} 页</span>
        <button type="button" class="btn btn-sm" :disabled="currentPage >= totalPages" @click="currentPage += 1">
          下一页
        </button>
      </div>
    </div>

    <CreateProblemModal
      v-if="showCreate"
      @close="showCreate = false"
      @created="onCreated"
    />

    <BatchImportModal
      v-if="showBatch"
      :existing-titles="problems.map((p) => p.title)"
      @close="showBatch = false"
      @imported="onBatchImported"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { fetchProblems, fetchSubmissions } from '../api/client'
import BatchImportModal from '../components/BatchImportModal.vue'
import CreateProblemModal from '../components/CreateProblemModal.vue'
import { isInDefaultTodo, toggleDefaultTodo } from '../utils/todoStore'
import { ensureHot100ManifestLoaded, getCategoryForProblem, hot100State } from '../utils/hot100Store'

const props = defineProps({
  currentUser: { type: Object, default: null },
})

const problems = ref([])
const solvedMap = ref({})
const loading = ref(true)
const errorMsg = ref('')
const successMsg = ref('')
const keyword = ref('')
const selectedDifficulty = ref('ALL')
const selectedCategory = ref('ALL')
const selectedStatus = ref('ALL')
const onlyTodo = ref(false)
const currentPage = ref(1)
const pageSize = ref(20)
const showCreate = ref(false)
const showBatch = ref(false)

const difficulties = [
  { label: '全部', value: 'ALL' },
  { label: 'Easy', value: 'Easy' },
  { label: 'Medium', value: 'Medium' },
  { label: 'Hard', value: 'Hard' },
]

const isAdmin = computed(() => Boolean(props.currentUser && props.currentUser.role === 'admin'))

function statusOf(problemId) {
  return solvedMap.value[String(problemId)] || 'TODO'
}

const solvedCount = computed(() => problems.value.filter((p) => statusOf(p.id) === 'AC').length)

const filteredProblems = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return problems.value.filter((p) => {
    const matchDiff = selectedDifficulty.value === 'ALL' || p.difficulty === selectedDifficulty.value
    const matchKw = !kw || String(p.id).includes(kw) || (p.title || '').toLowerCase().includes(kw)
    const matchStatus = !props.currentUser || selectedStatus.value === 'ALL' || statusOf(p.id) === selectedStatus.value
    const matchTodo = !onlyTodo.value || isInDefaultTodo(p.id)
    let matchCat = true
    if (selectedCategory.value === 'HOT100') {
      matchCat = Boolean(getCategoryForProblem(p))
    } else if (selectedCategory.value !== 'ALL') {
      matchCat = getCategoryForProblem(p) === selectedCategory.value
    }
    return matchDiff && matchKw && matchStatus && matchTodo && matchCat
  })
})

const totalPages = computed(() => Math.max(1, Math.ceil(filteredProblems.value.length / pageSize.value)))

const pagedProblems = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value
  return filteredProblems.value.slice(start, start + pageSize.value)
})

watch([keyword, selectedDifficulty, selectedCategory, selectedStatus, onlyTodo, pageSize], () => {
  currentPage.value = 1
})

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
      if (item.status === 'AC') {
        map[key] = 'AC'
      } else if (map[key] !== 'AC') {
        map[key] = 'ATTEMPTED'
      }
    }
    solvedMap.value = map
  } catch {
    // ignore transient status errors
  }
}

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    problems.value = await fetchProblems()
    await loadSolvedStatus()
  } catch (err) {
    errorMsg.value = err.message || '加载失败'
  } finally {
    loading.value = false
  }
}

function showSuccess(msg) {
  successMsg.value = msg
  setTimeout(() => {
    if (successMsg.value === msg) successMsg.value = ''
  }, 5000)
}

async function onCreated(id) {
  showCreate.value = false
  await load()
  showSuccess(`题目 #${id} 发布成功`)
}

async function onBatchImported({ success, failed }) {
  await load()
  showSuccess(`批量导入完成：成功 ${success} 题` + (failed ? `，失败 ${failed} 题` : ''))
}

watch(() => props.currentUser, (u) => {
  if (u) loadSolvedStatus()
  else {
    solvedMap.value = {}
    selectedStatus.value = 'ALL'
  }
})

onMounted(() => {
  ensureHot100ManifestLoaded()
  load()
})
</script>

<style scoped>
.filter-input {
  flex: 1;
  min-width: 200px;
  max-width: 300px;
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13.5px;
}
.status-select {
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13px;
  background: #fff;
}
.btn-filter {
  padding: 5px 12px;
  font-size: 13px;
}
.btn-filter-active {
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
}
.btn-filter-active:hover {
  background: var(--primary-hover);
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
.btn-todo-active {
  background: #fef3c7;
  border-color: #fcd34d;
  color: #b45309;
  font-weight: 600;
}
.btn-sm {
  padding: 4px 10px;
  font-size: 12px;
}
</style>
