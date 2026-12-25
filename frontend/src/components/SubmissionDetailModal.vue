<template>
  <div class="modal-mask" @click.self="$emit('close')">
    <div class="card modal-box">
      <div class="modal-head">
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
          <strong style="font-size:17px">提交详情 #{{ submissionId }}</strong>
          <span v-if="detail" :class="['status-pill', `status-${detail.status}`]">{{ detail.status }}</span>
          <span v-if="detail" class="badge" style="background:#f1f5f9;color:#334155">{{ detail.language }}</span>
        </div>
        <button type="button" class="btn" @click="$emit('close')">关闭</button>
      </div>

      <div v-if="loading" style="padding:24px 0;color:var(--muted)">加载提交详情中...</div>
      <div v-else-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
      <div v-else-if="detail" style="display:flex;flex-direction:column;gap:14px">
        <!-- 状态与通过进度条 -->
        <div class="meta-box">
          <div style="display:flex;justify-content:space-between;align-items:center;font-size:13px;margin-bottom:6px;flex-wrap:wrap;gap:8px">
            <span>
              通过测试点：<strong>{{ detail.passed_cases ?? 0 }} / {{ detail.total_cases ?? 0 }}</strong>
              <span v-if="detail.total_cases > 0" style="color:var(--muted)">（{{ passPercent }}%）</span>
            </span>
            <span style="color:var(--muted)">
              耗时 {{ detail.time_ms ?? 0 }} ms · 内存 {{ detail.memory_kb ?? 0 }} KB
            </span>
          </div>
          <div class="progress-track">
            <div
              :class="['progress-fill', progressClass]"
              :style="{ width: `${passPercent}%` }"
            ></div>
          </div>
        </div>

        <div v-if="detail.error_output">
          <div class="sec-label">错误输出</div>
          <pre class="err-pre">{{ detail.error_output }}</pre>
        </div>

        <div v-if="detail.failed_case">
          <div class="sec-label">首个失败用例 (#{{ detail.failed_case.case_index }})</div>
          <div class="diff-grid">
            <div>
              <div class="diff-label">输入</div>
              <pre>{{ detail.failed_case.input }}</pre>
            </div>
            <div>
              <div class="diff-label">期望输出</div>
              <pre>{{ detail.failed_case.expected }}</pre>
            </div>
            <div>
              <div class="diff-label">实际输出</div>
              <pre>{{ detail.failed_case.actual }}</pre>
            </div>
          </div>
        </div>

        <!-- 提交代码 -->
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px;flex-wrap:wrap">
            <div class="sec-label" style="margin:0">提交代码</div>
            <div style="display:flex;gap:8px">
              <button type="button" class="btn btn-sm" @click="copyCode">{{ copied ? '已复制' : '复制代码' }}</button>
              <button
                v-if="showLoadButton"
                type="button"
                class="btn btn-sm btn-primary"
                @click="$emit('load-code', { problemId: detail.problem_id, language: detail.language, code: detail.code })"
              >
                {{ loadLabel }}
              </button>
              <button
                v-if="isTerminal"
                type="button"
                class="btn btn-sm btn-ai"
                @click="$emit('diagnose', detail.id)"
              >
                {{ detail.status === 'AC' ? 'AI 代码优化' : 'AI Debug 诊断' }}
              </button>
            </div>
          </div>
          <pre class="code-view"><code>{{ detail.code }}</code></pre>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { fetchSubmission } from '../api/client'

const props = defineProps({
  submissionId: { type: [Number, String], required: true },
  showLoadButton: { type: Boolean, default: true },
  loadLabel: { type: String, default: '载入到编辑器' },
})
defineEmits(['close', 'load-code', 'diagnose'])

const TERMINAL_STATES = new Set(['AC', 'WA', 'TLE', 'RE', 'CE', 'SE'])
const detail = ref(null)
const loading = ref(true)
const errorMsg = ref('')
const copied = ref(false)

const isTerminal = computed(() => Boolean(detail.value && TERMINAL_STATES.has(detail.value.status)))

const passPercent = computed(() => {
  if (!detail.value || !detail.value.total_cases) return 0
  return Math.round(((detail.value.passed_cases || 0) / detail.value.total_cases) * 100)
})

const progressClass = computed(() => {
  if (!detail.value) return 'primary'
  if (detail.value.status === 'AC') return 'ac'
  if (detail.value.status === 'TLE') return 'warn'
  if (detail.value.status === 'PENDING' || detail.value.status === 'JUDGING') return 'primary'
  return 'err'
})

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    detail.value = await fetchSubmission(props.submissionId)
  } catch (err) {
    errorMsg.value = err.message || '获取提交详情失败'
  } finally {
    loading.value = false
  }
}

async function copyCode() {
  if (!detail.value?.code) return
  try {
    await navigator.clipboard.writeText(detail.value.code)
    copied.value = true
    setTimeout(() => { copied.value = false }, 1500)
  } catch {
    // ignore clipboard failures
  }
}

watch(() => props.submissionId, load)
onMounted(load)
</script>

<style scoped>
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 55;
  padding: 16px;
}
.modal-box {
  width: 780px;
  max-width: 96vw;
  max-height: 88vh;
  overflow-y: auto;
}
.modal-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-bottom: 10px;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--border);
}
.meta-box {
  background: #f8fafc;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
}
.sec-label {
  font-size: 13px;
  font-weight: 700;
  color: var(--text);
  margin-bottom: 6px;
}
.err-pre {
  background: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}
.diff-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
@media (max-width: 680px) {
  .diff-grid { grid-template-columns: 1fr; }
}
.diff-label {
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 2px;
}
.code-view {
  max-height: 360px;
  overflow: auto;
  background: #0f172a;
  color: #e2e8f0;
  border-color: #1e293b;
  font-size: 13px;
  line-height: 1.5;
}
.btn-sm {
  padding: 4px 10px;
  font-size: 12px;
}
</style>
