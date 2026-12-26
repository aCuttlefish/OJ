<template>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;gap:12px;flex-wrap:wrap">
      <div>
        <h2 style="margin:0;font-size:20px">我的提交记录</h2>
      </div>
      <button v-if="currentUser" type="button" class="btn" @click="load">刷新</button>
    </div>

    <div v-if="!currentUser" style="padding:36px 0;text-align:center;color:var(--muted)">
      <p style="margin:0 0 12px">登录后可查看个人全部提交记录与代码</p>
      <button type="button" class="btn btn-primary" @click="emit('require-login')">登录 / 注册</button>
    </div>

    <template v-else>
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:14px">
        <button
          v-for="st in statuses"
          :key="st.value"
          type="button"
          :class="['btn', 'btn-filter', statusFilter === st.value && 'btn-filter-active']"
          @click="statusFilter = st.value"
        >
          {{ st.label }}
        </button>
      </div>

      <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
      <div v-else-if="loading" style="color:var(--muted);padding:20px 0">加载提交记录中...</div>
      <div v-else-if="filteredItems.length === 0" style="color:var(--muted);padding:24px 0;text-align:center">
        暂无符合条件的提交记录
      </div>
      <table v-else class="sub-table">
        <thead>
          <tr>
            <th>提交 ID</th>
            <th>题目</th>
            <th>状态</th>
            <th>语言</th>
            <th>通过</th>
            <th>耗时 / 内存</th>
            <th>提交时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in filteredItems" :key="item.id">
            <td>#{{ item.id }}</td>
            <td style="font-weight:600">
              <router-link :to="`/problems/${item.problem_id}`">
                #{{ item.problem_id }} {{ item.problem_title }}
              </router-link>
            </td>
            <td><span :class="['status-pill', `status-${item.status}`]">{{ item.status }}</span></td>
            <td>{{ item.language }}</td>
            <td>{{ item.passed_cases ?? 0 }} / {{ item.total_cases ?? 0 }}</td>
            <td style="color:var(--muted);font-size:12.5px">
              {{ item.time_ms ?? 0 }} ms / {{ item.memory_kb ?? 0 }} KB
            </td>
            <td style="color:var(--muted);font-size:12.5px">{{ formatTime(item.created_at) }}</td>
            <td>
              <div style="display:flex;gap:6px">
                <button type="button" class="btn btn-sm" @click="viewingSubmissionId = item.id">查看代码</button>
                <button
                  v-if="canDiagnose(item.status)"
                  type="button"
                  class="btn btn-sm btn-ai"
                  @click="diagnoseSubmissionId = item.id"
                >
                  {{ item.status === 'AC' ? '优化' : '诊断' }}
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <!-- 分页 -->
      <div v-if="total > pageSize" style="display:flex;justify-content:flex-end;align-items:center;gap:10px;margin-top:14px;font-size:13px">
        <span style="color:var(--muted)">共 {{ total }} 条</span>
        <button type="button" class="btn btn-sm" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
        <span>第 {{ page }} / {{ totalPages }} 页</span>
        <button type="button" class="btn btn-sm" :disabled="page >= totalPages" @click="goPage(page + 1)">下一页</button>
      </div>
    </template>

    <SubmissionDetailModal
      v-if="viewingSubmissionId"
      :submission-id="viewingSubmissionId"
      load-label="去题目并载入代码"
      @close="viewingSubmissionId = null"
      @load-code="onJumpAndLoad"
      @diagnose="(id) => { viewingSubmissionId = null; diagnoseSubmissionId = id }"
    />

    <AiDiagnoseDrawer
      v-if="diagnoseSubmissionId"
      :submission-id="diagnoseSubmissionId"
      :show-apply-button="false"
      @close="diagnoseSubmissionId = null"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { fetchSubmissions } from '../api/client'
import AiDiagnoseDrawer from '../components/AiDiagnoseDrawer.vue'
import SubmissionDetailModal from '../components/SubmissionDetailModal.vue'

const props = defineProps({
  currentUser: { type: Object, default: null },
})
const emit = defineEmits(['require-login'])
const router = useRouter()

const TERMINAL_STATES = new Set(['AC', 'WA', 'TLE', 'MLE', 'RE', 'CE', 'SE'])
const statuses = [
  { label: '全部', value: 'ALL' },
  { label: 'AC', value: 'AC' },
  { label: 'WA', value: 'WA' },
  { label: 'TLE', value: 'TLE' },
  { label: 'MLE', value: 'MLE' },
  { label: 'RE', value: 'RE' },
  { label: 'CE', value: 'CE' },
]

const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const statusFilter = ref('ALL')
const loading = ref(false)
const errorMsg = ref('')
const viewingSubmissionId = ref(null)
const diagnoseSubmissionId = ref(null)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))

const filteredItems = computed(() => {
  if (statusFilter.value === 'ALL') return items.value
  return items.value.filter((it) => it.status === statusFilter.value)
})

function canDiagnose(status) {
  return Boolean(status && TERMINAL_STATES.has(status))
}

function formatTime(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('zh-CN', { hour12: false })
}

async function load() {
  if (!props.currentUser) return
  loading.value = true
  errorMsg.value = ''
  try {
    const res = await fetchSubmissions(null, page.value, pageSize)
    items.value = res.items || []
    total.value = res.total ?? items.value.length
  } catch (err) {
    errorMsg.value = err.message || '加载提交记录失败'
  } finally {
    loading.value = false
  }
}

function goPage(p) {
  page.value = p
  load()
}

function onJumpAndLoad({ problemId }) {
  const sid = viewingSubmissionId.value
  viewingSubmissionId.value = null
  router.push({ path: `/problems/${problemId}`, query: { loadSubmission: String(sid) } })
}

watch(() => props.currentUser, (u) => {
  if (u) {
    page.value = 1
    load()
  } else {
    items.value = []
    total.value = 0
  }
})

onMounted(load)
</script>

<style scoped>
.sub-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13.5px;
}
.sub-table th {
  text-align: left;
  padding: 10px 8px;
  border-bottom: 2px solid var(--border);
  color: var(--muted);
}
.sub-table td {
  padding: 11px 8px;
  border-bottom: 1px solid var(--border);
}
.btn-filter {
  padding: 4px 12px;
  font-size: 12.5px;
}
.btn-filter-active {
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
}
.btn-filter-active:hover {
  background: var(--primary-hover);
}
.btn-sm {
  padding: 4px 9px;
  font-size: 12px;
}
</style>
