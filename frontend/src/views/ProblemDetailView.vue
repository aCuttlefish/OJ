<template>
  <div>
    <div style="margin-bottom:12px">
      <router-link to="/">← 返回题库列表</router-link>
    </div>

    <div v-if="loadError" class="alert-error">{{ loadError }}</div>
    <div v-else-if="!problem" class="card">加载题目详情中...</div>

    <div v-else class="split-grid">
      <!-- 左侧题面 -->
      <section class="card">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">
          <h2 style="margin:0;font-size:20px">#{{ problem.id }} {{ problem.title }}</h2>
          <span :class="['badge', `badge-${(problem.difficulty || 'Easy').toLowerCase()}`]">
            {{ problem.difficulty }}
          </span>
        </div>
        <div style="font-size:13px;color:var(--muted);margin-bottom:16px">
          时间限制: {{ problem.time_limit_ms }} ms · 内存限制: {{ problem.memory_limit_mb }} MB
        </div>

        <h4>题目描述</h4>
        <p style="white-space:pre-wrap;margin-top:4px">{{ problem.description }}</p>

        <h4>输入格式</h4>
        <p style="white-space:pre-wrap;margin-top:4px">{{ problem.input_desc }}</p>

        <h4>输出格式</h4>
        <p style="white-space:pre-wrap;margin-top:4px">{{ problem.output_desc }}</p>

        <h4>样例</h4>
        <div v-for="(s, idx) in problem.samples || []" :key="idx" style="margin-bottom:10px">
          <div style="font-size:12px;color:var(--muted)">样例 {{ idx + 1 }}</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
            <div>
              <div style="font-size:12px">输入</div>
              <pre>{{ s.input }}</pre>
            </div>
            <div>
              <div style="font-size:12px">输出</div>
              <pre>{{ s.output }}</pre>
            </div>
          </div>
        </div>
      </section>

      <!-- 右侧代码提交与结果区 -->
      <section style="display:flex;flex-direction:column;gap:14px">
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;gap:8px;flex-wrap:wrap">
            <div style="display:flex;align-items:center;gap:8px">
              <label style="font-size:13px;font-weight:600">语言:</label>
              <select v-model="language" class="select">
                <option value="python">python</option>
                <option value="cpp">cpp</option>
              </select>
            </div>
            <button v-if="Number(problem.id) === 5" class="btn" style="font-size:12px" @click="fillProblem5TLE">
              填入 O(N²) TLE 演示代码
            </button>
          </div>

          <textarea
            v-model="code"
            rows="13"
            class="editor"
            placeholder="在此输入 Python 或 C++ 代码..."
          ></textarea>

          <div v-if="submitError" class="alert-error" style="margin-top:10px">{{ submitError }}</div>

          <div style="display:flex;justify-content:flex-end;margin-top:10px;gap:8px">
            <button class="btn btn-primary" :disabled="submitting" @click="handleSubmit">
              {{ submitting ? '提交中...' : '提交判题' }}
            </button>
          </div>
        </div>

        <!-- 当前提交判题结果卡片 -->
        <div v-if="currentSubmission" class="card">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <div style="display:flex;align-items:center;gap:10px">
              <strong>提交 #{{ currentSubmission.id || currentSubmission.submission_id }}</strong>
              <span :class="['status-pill', `status-${currentSubmission.status}`]">
                {{ currentSubmission.status }}
              </span>
            </div>
            <button
              v-if="canDiagnose(currentSubmission.status)"
              class="btn btn-ai"
              @click="openDiagnose(currentSubmission.id || currentSubmission.submission_id)"
            >
              AI Debug 诊断
            </button>
          </div>

          <div style="font-size:13px;color:var(--muted);margin-top:8px">
            耗时: {{ currentSubmission.time_ms ?? 0 }} ms ·
            内存: {{ currentSubmission.memory_kb ?? 0 }} KB ·
            通过用例: {{ currentSubmission.passed_cases ?? 0 }} / {{ currentSubmission.total_cases ?? 0 }}
          </div>

          <div v-if="currentSubmission.error_output" style="margin-top:10px">
            <div style="font-size:12px;font-weight:600">错误输出</div>
            <pre>{{ currentSubmission.error_output }}</pre>
          </div>

          <div v-if="currentSubmission.failed_case" style="margin-top:10px">
            <div style="font-size:12px;font-weight:600">
              首个失败用例 (#{{ currentSubmission.failed_case.case_index }})
            </div>
            <pre>输入: {{ currentSubmission.failed_case.input }}
期望: {{ currentSubmission.failed_case.expected }}
实际: {{ currentSubmission.failed_case.actual }}</pre>
          </div>
        </div>

        <!-- 近期提交历史 -->
        <div v-if="currentUser && history.length > 0" class="card">
          <strong style="font-size:14px">我的本题提交记录</strong>
          <div style="margin-top:8px;display:flex;flex-direction:column;gap:6px;font-size:13px">
            <div
              v-for="item in history"
              :key="item.id"
              style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--border)"
            >
              <span>#{{ item.id }} ({{ item.language }}) · {{ item.time_ms }} ms</span>
              <div style="display:flex;align-items:center;gap:8px">
                <span :class="['status-pill', `status-${item.status}`]">{{ item.status }}</span>
                <button v-if="canDiagnose(item.status)" class="btn" style="padding:3px 8px;font-size:12px" @click="openDiagnose(item.id)">
                  诊断
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>

    <AiDiagnoseDrawer
      v-if="diagnoseSubmissionId"
      :submission-id="diagnoseSubmissionId"
      @close="diagnoseSubmissionId = null"
    />
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { fetchProblem, fetchSubmission, fetchSubmissions, submitCode } from '../api/client'
import AiDiagnoseDrawer from '../components/AiDiagnoseDrawer.vue'

const props = defineProps({
  currentUser: { type: Object, default: null },
})
const emit = defineEmits(['require-login'])

const route = useRoute()
const problem = ref(null)
const loadError = ref('')
const language = ref('python')
const code = ref('')
const submitting = ref(false)
const submitError = ref('')
const currentSubmission = ref(null)
const history = ref([])
const diagnoseSubmissionId = ref(null)

let pollTimer = null
const TERMINAL_STATES = new Set(['AC', 'WA', 'TLE', 'RE', 'CE', 'SE'])

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function canDiagnose(status) {
  return Boolean(status && status !== 'PENDING' && status !== 'JUDGING' && status !== 'AC')
}

function openDiagnose(id) {
  diagnoseSubmissionId.value = id
}

function fillProblem5TLE() {
  language.value = 'python'
  code.value = `n = int(input())\ncnt = 0\nfor x in range(2, n):\n    ok = True\n    for d in range(2, x):\n        if x % d == 0:\n            ok = False\n            break\n    if ok:\n        cnt += 1\nprint(cnt)\n`
}

async function loadProblem() {
  loadError.value = ''
  try {
    problem.value = await fetchProblem(route.params.id)
    if (props.currentUser) {
      await loadHistory()
    }
  } catch (err) {
    loadError.value = err.message || '加载题目失败'
  }
}

async function loadHistory() {
  try {
    const res = await fetchSubmissions(route.params.id)
    history.value = res.items || []
  } catch {
    // ignore unauthenticated history fetch
  }
}

async function handleSubmit() {
  if (!props.currentUser) {
    emit('require-login')
    return
  }
  if (!code.value.trim()) {
    submitError.value = '代码不能为空'
    return
  }

  submitError.value = ''
  submitting.value = true
  stopPolling()

  try {
    const res = await submitCode(route.params.id, language.value, code.value)
    const subId = res.submission_id
    currentSubmission.value = { id: subId, status: res.status || 'PENDING' }

    pollTimer = setInterval(async () => {
      try {
        const detail = await fetchSubmission(subId)
        currentSubmission.value = detail
        if (TERMINAL_STATES.has(detail.status)) {
          stopPolling()
          loadHistory()
        }
      } catch {
        // keep polling briefly if transient error
      }
    }, 1000)
  } catch (err) {
    submitError.value = err.message || '提交失败'
  } finally {
    submitting.value = false
  }
}

watch(() => props.currentUser, (u) => {
  if (u) loadHistory()
  else history.value = []
})

onMounted(loadProblem)
onUnmounted(stopPolling)
</script>

<style scoped>
.split-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
@media (max-width: 900px) {
  .split-grid {
    grid-template-columns: 1fr;
  }
}
h4 {
  margin: 14px 0 4px;
  font-size: 14px;
}
.select {
  padding: 5px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 14px;
}
.editor {
  width: 100%;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 13px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  resize: vertical;
}
</style>
