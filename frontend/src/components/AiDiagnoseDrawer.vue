<template>
  <div class="drawer-mask" @click.self="handleClose">
    <aside class="drawer">
      <div class="drawer-header">
        <div>
          <strong style="font-size:16px">AI 调试助手</strong>
          <div style="font-size:12px;color:var(--muted)">提交 #{{ submissionId }} · 智能代码分析</div>
        </div>
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <select
            v-if="availableModels.length > 0"
            v-model="selectedProvider"
            class="model-select"
            :disabled="running"
            aria-label="选择大模型"
            @change="handleProviderChange"
          >
            <option value="">默认（{{ defaultModelLabel }}）</option>
            <option
              v-for="item in availableModels"
              :key="item.id"
              :value="item.id"
              :disabled="!item.available"
            >
              {{ item.label }}{{ item.available ? '' : '（未配置）' }}
            </option>
          </select>
          <div class="mode-toggle" role="tablist" aria-label="诊断模式">
            <button
              type="button"
              class="mode-btn"
              :class="{ active: mode === 'fix' }"
              :disabled="running"
              @click="switchMode('fix')"
            >
              完整修复
            </button>
            <button
              type="button"
              class="mode-btn"
              :class="{ active: mode === 'hint' }"
              :disabled="running"
              @click="switchMode('hint')"
            >
              启发提示
            </button>
          </div>
          <button type="button" class="btn header-btn" :disabled="running" @click="resetAndRun">清空重来</button>
          <button type="button" class="btn header-btn" @click="handleClose">关闭</button>
        </div>
      </div>

      <div ref="scrollArea" class="chat-scroll">
        <div v-if="turns.length === 0 && !running" class="empty-tip">
          输入问题或点击下方快捷提问开始分析。
        </div>

        <template v-for="turn in turns" :key="turn.id">
          <!-- 用户追问气泡（仅显示主动输入的提问） -->
          <div v-if="turn.role === 'user' && turn.display" class="user-bubble">
            {{ turn.content }}
          </div>

          <!-- 助手回复卡片 -->
          <div v-else-if="turn.role === 'assistant'" class="assistant-block">
            <div v-if="turn.circuit" class="alert-warn">
              <strong>服务熔断 / 降级提示</strong>
              <div>{{ turn.circuit }}</div>
            </div>
            <div v-if="turn.error" class="alert-error">
              <strong>请求失败</strong>
              <div>{{ turn.error }}</div>
            </div>

            <div v-if="turn.toolSteps.length > 0" class="tool-list">
              <div style="font-size:12px;font-weight:700;color:var(--muted)">分析过程</div>
              <div v-for="(step, idx) in turn.toolSteps" :key="idx" class="tool-card">
                <div style="display:flex;justify-content:space-between;align-items:center">
                  <code>{{ step.tool }}</code>
                  <span
                    class="badge"
                    :style="step.summary ? 'background:#dcfce7;color:#166534' : 'background:#e0f2fe;color:#075985'"
                  >
                    {{ step.summary ? '已完成' : '调用中' }}
                  </span>
                </div>
                <div v-if="step.args" class="tool-detail">
                  参数: {{ JSON.stringify(step.args) }}
                </div>
                <div v-if="step.summary" class="tool-summary">
                  结果: {{ step.summary }}
                </div>
              </div>
            </div>

            <div v-if="turn.content || (!turn.done && !turn.error && !turn.circuit)" class="card assistant-card">
              <div class="assistant-card-head">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                  <span style="font-size:12px;font-weight:700;color:var(--muted)">
                    {{ turn.mode === 'hint' ? '启发式引导' : '诊断与修复建议' }}
                  </span>
                  <span v-if="turn.cached" class="badge" style="background:#dbeafe;color:#1e40af">已缓存</span>
                  <span v-if="turn.mock" class="badge" style="background:#f3e8ff;color:#6b21a8">离线模式</span>
                </div>
                <div v-if="turn.content" style="display:flex;gap:6px">
                  <button type="button" class="btn action-btn" @click="copyTurn(turn)">
                    {{ copiedId === turn.id ? '已复制' : '复制' }}
                  </button>
                  <button
                    v-if="showApplyButton && turn.mode === 'fix' && getSuggestedCode(turn.content)"
                    type="button"
                    class="btn action-btn btn-primary"
                    @click="applySuggestedCode(turn.content)"
                  >
                    应用代码到编辑器
                  </button>
                </div>
              </div>

              <div v-if="turn.content" class="markdown-body" v-html="renderTurnMarkdown(turn.content)"></div>
              <div v-else class="thinking-hint">正在分析提交并调用工具...</div>

              <div v-if="turn.done" class="telemetry-footer">
                <span>{{ turn.mode === 'hint' ? '启发提示' : '完整修复' }}</span>
                <span v-if="turn.model">模型 {{ turn.model }}</span>
                <span v-if="turn.cached">已缓存</span>
                <span v-if="turn.mock">离线模式</span>
                <span v-if="turn.durationMs > 0">耗时 {{ formatDuration(turn.durationMs) }}</span>
                <span>沙箱 {{ turn.dryRunCount }} 次</span>
                <span v-if="turn.usage.total_tokens > 0">
                  Token: 输入 {{ turn.usage.prompt_tokens }} / 输出 {{ turn.usage.completion_tokens }}（共 {{ turn.usage.total_tokens }}）
                </span>
              </div>
            </div>

            <div v-if="turn.degraded" class="alert-warn">
              模型响应超时，已展示基础诊断分析。
            </div>
          </div>
        </template>
      </div>

      <div class="composer">
        <div class="chips-row">
          <button
            v-for="q in quickQuestions"
            :key="q"
            type="button"
            class="chip-btn"
            :disabled="running"
            @click="askQuick(q)"
          >
            {{ q }}
          </button>
        </div>
        <div class="input-row">
          <input
            v-model="question"
            class="q-input"
            :placeholder="turns.length > 0 ? '继续追问，如：边界条件怎么处理？' : '可选提问，如：为什么超时？怎么改？'"
            :disabled="running"
            @keyup.enter="sendQuestion"
          />
          <button class="btn btn-ai" :disabled="running" @click="sendQuestion">
            {{ running ? '诊断中...' : (turns.length > 0 ? '发送' : '开始诊断') }}
          </button>
        </div>
      </div>
    </aside>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { diagnoseStream, fetchAiModels } from '../api/client'
import { extractLastCodeBlock, renderMarkdown } from '../utils/markdown'

const props = defineProps({
  submissionId: { type: [Number, String], required: true },
  showApplyButton: { type: Boolean, default: true },
})
const emit = defineEmits(['close', 'apply-code'])

const mode = ref('fix')
const availableModels = ref([])
const defaultProvider = ref('')
const selectedProvider = ref('')
const defaultModelLabel = computed(() => {
  const found = availableModels.value.find((m) => m.id === defaultProvider.value)
  return found ? found.label : (defaultProvider.value || '跟随配置')
})
const question = ref('')
const quickQuestions = [
  '为什么报错？怎么改？',
  '时间复杂度还能优化吗？',
  '帮我检查边界条件',
]
const running = ref(false)
const turns = ref([])
const copiedId = ref(null)
const scrollArea = ref(null)

let nextTurnId = 1
let abortCtrl = null

onMounted(async () => {
  try {
    const info = await fetchAiModels()
    if (info && Array.isArray(info.models)) {
      availableModels.value = info.models
      defaultProvider.value = info.default_provider || ''
    }
  } catch {
    // 兼容旧版后端或网关异常时仍可直接诊断
  }
  runTurn('', { displayUser: false })
})

onUnmounted(() => {
  if (abortCtrl) abortCtrl.abort()
})

function handleClose() {
  if (abortCtrl) abortCtrl.abort()
  emit('close')
}

function formatDuration(ms) {
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`
  return `${ms}ms`
}

function renderTurnMarkdown(text) {
  return renderMarkdown(text || '')
}

function getSuggestedCode(text) {
  return extractLastCodeBlock(text || '')
}

async function scrollToBottom() {
  await nextTick()
  const el = scrollArea.value
  if (el) el.scrollTop = el.scrollHeight
}

function buildHistoryPayload() {
  // 取最近 6 条已完成且有正文的对话，保持 user/assistant 交替
  return turns.value
    .filter((t) => t.content && (t.role === 'user' || (t.role === 'assistant' && t.done && !t.error && !t.circuit)))
    .slice(-6)
    .map((t) => ({ role: t.role, content: t.content }))
}

function switchMode(nextMode) {
  if (running.value || mode.value === nextMode) return
  mode.value = nextMode
  resetAndRun()
}

function handleProviderChange() {
  if (running.value) return
  resetAndRun()
}

function resetAndRun() {
  if (running.value) return
  turns.value = []
  question.value = ''
  runTurn('', { displayUser: false })
}

function askQuick(q) {
  if (running.value) return
  question.value = q
  sendQuestion()
}

function sendQuestion() {
  if (running.value) return
  const q = question.value.trim()
  question.value = ''
  runTurn(q, { displayUser: Boolean(q) })
}

async function copyTurn(turn) {
  if (!turn.content) return
  try {
    await navigator.clipboard.writeText(turn.content)
    copiedId.value = turn.id
    setTimeout(() => {
      if (copiedId.value === turn.id) copiedId.value = null
    }, 1500)
  } catch {
    // ignore clipboard failures
  }
}

function applySuggestedCode(text) {
  const code = getSuggestedCode(text)
  if (!code) return
  emit('apply-code', code)
}

async function runTurn(userQuestion, { displayUser }) {
  if (running.value) return
  if (abortCtrl) abortCtrl.abort()
  abortCtrl = new AbortController()

  const history = buildHistoryPayload()
  const currentMode = mode.value

  turns.value.push({
    id: nextTurnId++,
    role: 'user',
    content: userQuestion || (currentMode === 'hint' ? '请给我启发式提示' : '请诊断这次提交'),
    display: displayUser,
  })

  const assistantTurn = {
    id: nextTurnId++,
    role: 'assistant',
    mode: currentMode,
    provider: selectedProvider.value || '',
    model: '',
    toolSteps: [],
    content: '',
    degraded: false,
    cached: false,
    mock: false,
    usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 },
    durationMs: 0,
    dryRunCount: 0,
    error: '',
    circuit: '',
    done: false,
  }
  turns.value.push(assistantTurn)
  const reactiveTurn = turns.value[turns.value.length - 1]

  running.value = true
  const startedAt = performance.now()
  await scrollToBottom()

  try {
    await diagnoseStream(
      {
        submissionId: props.submissionId,
        userQuestion,
        mode: currentMode,
        provider: selectedProvider.value,
        history,
      },
      {
        signal: abortCtrl.signal,
        onHttpError(err) {
          if (err.code === 50301 || err.status === 503) {
            reactiveTurn.circuit = 'AI 服务暂时不可用，核心判题功能不受影响，请稍后重试。'
          } else {
            reactiveTurn.error = `${err.message || '诊断请求失败'} (code: ${err.code || err.status})`
          }
          reactiveTurn.done = true
          reactiveTurn.durationMs = Math.round(performance.now() - startedAt)
          scrollToBottom()
        },
        onEvent(eventType, data) {
          if (eventType === 'tool_call') {
            reactiveTurn.toolSteps.push({ tool: data.tool, args: data.args, summary: '' })
            if (data.tool === 'run_dry_judge') {
              reactiveTurn.dryRunCount += 1
            }
          } else if (eventType === 'tool_result') {
            const pending = [...reactiveTurn.toolSteps]
              .reverse()
              .find((s) => s.tool === data.tool && !s.summary)
            if (pending) {
              pending.summary = data.summary
            } else {
              reactiveTurn.toolSteps.push({ tool: data.tool, args: null, summary: data.summary })
            }
          } else if (eventType === 'token') {
            reactiveTurn.content += data.content || ''
          } else if (eventType === 'error') {
            reactiveTurn.degraded = true
            reactiveTurn.done = true
            reactiveTurn.durationMs = Math.round(performance.now() - startedAt)
          } else if (eventType === 'done') {
            reactiveTurn.cached = Boolean(data.cached)
            reactiveTurn.mock = Boolean(data.mock)
            if (data.mode === 'fix' || data.mode === 'hint') {
              reactiveTurn.mode = data.mode
            }
            if (data.provider) reactiveTurn.provider = String(data.provider)
            if (data.model) reactiveTurn.model = String(data.model)
            if (data.usage && typeof data.usage === 'object') {
              reactiveTurn.usage = {
                prompt_tokens: Number(data.usage.prompt_tokens || 0),
                completion_tokens: Number(data.usage.completion_tokens || 0),
                total_tokens: Number(data.usage.total_tokens || 0),
              }
            }
            reactiveTurn.done = true
            reactiveTurn.durationMs = Math.round(performance.now() - startedAt)
          }
          scrollToBottom()
        },
      }
    )
  } catch (err) {
    if (err.name !== 'AbortError') {
      reactiveTurn.error = err.message || '连接中断'
      reactiveTurn.done = true
      reactiveTurn.durationMs = Math.round(performance.now() - startedAt)
    }
  } finally {
    if (!reactiveTurn.done && !reactiveTurn.error && !reactiveTurn.circuit) {
      reactiveTurn.done = true
      reactiveTurn.durationMs = Math.round(performance.now() - startedAt)
    }
    running.value = false
    scrollToBottom()
  }
}
</script>

<style scoped>
.drawer-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.35);
  display: flex;
  justify-content: flex-end;
  z-index: 60;
}
.drawer {
  width: 600px;
  max-width: 96vw;
  height: 100%;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  box-shadow: -4px 0 24px rgba(0, 0, 0, 0.12);
}
.drawer-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 14px 18px;
  border-bottom: 1px solid var(--border);
}
.mode-toggle {
  display: inline-flex;
  border: 1px solid var(--border);
  border-radius: 6px;
  overflow: hidden;
  background: #f1f5f9;
}
.model-select {
  border: 1px solid var(--border);
  border-radius: 6px;
  background: #ffffff;
  color: #334155;
  font-size: 12px;
  padding: 4px 8px;
  max-width: 170px;
  cursor: pointer;
}
.model-select:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}
.mode-btn {
  border: none;
  background: transparent;
  color: #475569;
  font-size: 12px;
  padding: 4px 10px;
  cursor: pointer;
}
.mode-btn.active {
  background: #2563eb;
  color: #ffffff;
  font-weight: 600;
}
.mode-btn:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}
.header-btn {
  padding: 4px 10px;
  font-size: 12px;
}
.chat-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 14px 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.empty-tip {
  color: var(--muted);
  font-size: 13px;
  padding: 12px 0;
}
.user-bubble {
  align-self: flex-end;
  max-width: 85%;
  background: #eff6ff;
  color: #1e3a8a;
  border: 1px solid #bfdbfe;
  border-radius: 10px 10px 2px 10px;
  padding: 8px 12px;
  font-size: 13px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}
.assistant-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tool-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tool-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
  background: #ffffff;
}
.tool-detail {
  font-size: 12px;
  color: #475569;
  margin-top: 3px;
  word-break: break-all;
}
.tool-summary {
  font-size: 12px;
  color: #0f172a;
  margin-top: 3px;
}
.assistant-card {
  background: #f8fafc;
}
.assistant-card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  gap: 8px;
  flex-wrap: wrap;
}
.thinking-hint {
  font-size: 13px;
  color: var(--muted);
}
.telemetry-footer {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  font-size: 11px;
  color: #64748b;
}
.composer {
  border-top: 1px solid var(--border);
  padding: 10px 18px 14px;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.chips-row {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.input-row {
  display: flex;
  gap: 8px;
}
.q-input {
  flex: 1;
  padding: 7px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 14px;
}
.chip-btn {
  border: 1px solid var(--border);
  background: #f8fafc;
  color: #334155;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}
.chip-btn:hover:not(:disabled) {
  background: #e2e8f0;
  color: #0f172a;
}
.chip-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.action-btn {
  padding: 3px 9px;
  font-size: 12px;
}
</style>
