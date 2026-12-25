<template>
  <div class="drawer-mask" @click.self="handleClose">
    <aside class="drawer">
      <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border);padding-bottom:12px">
        <div>
          <strong style="font-size:16px">AI 调试助手</strong>
          <div style="font-size:12px;color:var(--muted)">提交 #{{ submissionId }} · 智能代码分析</div>
        </div>
        <button class="btn" @click="handleClose">关闭</button>
      </div>

      <div style="display:flex;gap:8px;margin:12px 0 8px">
        <input
          v-model="question"
          class="q-input"
          placeholder="可选提问，如：为什么超时？怎么改？"
          @keyup.enter="runDiagnose"
        />
        <button class="btn btn-ai" :disabled="running" @click="runDiagnose">
          {{ running ? '诊断中...' : '开始诊断' }}
        </button>
      </div>

      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px">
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

      <div style="flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:10px">
        <!-- 熔断或 HTTP 错误卡片 -->
        <div v-if="circuitMessage" class="alert-warn">
          <strong>服务熔断 / 降级提示</strong>
          <div>{{ circuitMessage }}</div>
        </div>
        <div v-if="httpError" class="alert-error">
          <strong>请求失败</strong>
          <div>{{ httpError }}</div>
        </div>

        <!-- 工具调用轨迹卡片（缓存命中时可能无此区） -->
        <div v-if="toolSteps.length > 0" style="display:flex;flex-direction:column;gap:8px">
          <div style="font-size:12px;font-weight:700;color:var(--muted)">分析过程</div>
          <div v-for="(step, idx) in toolSteps" :key="idx" class="tool-card">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <code>{{ step.tool }}</code>
              <span class="badge" :style="step.summary ? 'background:#dcfce7;color:#166534' : 'background:#e0f2fe;color:#075985'">
                {{ step.summary ? '已完成' : '调用中' }}
              </span>
            </div>
            <div v-if="step.args" style="font-size:12px;color:#475569;margin-top:4px;word-break:break-all">
              参数: {{ JSON.stringify(step.args) }}
            </div>
            <div v-if="step.summary" style="font-size:12px;color:#0f172a;margin-top:4px">
              结果: {{ step.summary }}
            </div>
          </div>
        </div>

        <!-- 流式 Markdown 正文 -->
        <div v-if="tokensText" class="card" style="background:#f8fafc">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap">
            <div style="display:flex;align-items:center;gap:6px">
              <span style="font-size:12px;font-weight:700;color:var(--muted)">诊断与修复建议</span>
              <span v-if="meta.cached" class="badge" style="background:#dbeafe;color:#1e40af">已缓存</span>
              <span v-if="meta.mock" class="badge" style="background:#f3e8ff;color:#6b21a8">离线模式</span>
            </div>
            <div style="display:flex;gap:6px">
              <button type="button" class="btn action-btn" @click="copyAdvice">
                {{ copied ? '已复制' : '复制建议' }}
              </button>
              <button
                v-if="showApplyButton && extractedCode"
                type="button"
                class="btn action-btn btn-primary"
                @click="applySuggestedCode"
              >
                应用代码到编辑器
              </button>
            </div>
          </div>
          <div class="markdown-body" v-html="renderedMarkdown"></div>
        </div>

        <!-- 50302 规则降级提醒 -->
        <div v-if="degradedBanner" class="alert-warn">
          {{ degradedBanner }}
        </div>
      </div>
    </aside>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { diagnoseStream } from '../api/client'
import { extractLastCodeBlock, renderMarkdown } from '../utils/markdown'

const props = defineProps({
  submissionId: { type: [Number, String], required: true },
  showApplyButton: { type: Boolean, default: true },
})
const emit = defineEmits(['close', 'apply-code'])

const question = ref('')
const quickQuestions = [
  '为什么报错？怎么改？',
  '时间复杂度还能优化吗？',
  '帮我检查边界条件',
]
const running = ref(false)
const toolSteps = ref([])
const tokensText = ref('')
const circuitMessage = ref('')
const httpError = ref('')
const degradedBanner = ref('')
const meta = ref({ cached: false, mock: false })
const copied = ref(false)
let abortCtrl = null

const renderedMarkdown = computed(() => renderMarkdown(tokensText.value))
const extractedCode = computed(() => extractLastCodeBlock(tokensText.value))

onMounted(() => {
  runDiagnose()
})

onUnmounted(() => {
  if (abortCtrl) abortCtrl.abort()
})

function handleClose() {
  if (abortCtrl) abortCtrl.abort()
  emit('close')
}

function askQuick(q) {
  question.value = q
  runDiagnose()
}

async function copyAdvice() {
  if (!tokensText.value) return
  try {
    await navigator.clipboard.writeText(tokensText.value)
    copied.value = true
    setTimeout(() => { copied.value = false }, 1500)
  } catch {
    // ignore clipboard failures
  }
}

function applySuggestedCode() {
  if (!extractedCode.value) return
  emit('apply-code', extractedCode.value)
}

async function runDiagnose() {
  if (running.value) return
  if (abortCtrl) abortCtrl.abort()
  abortCtrl = new AbortController()

  running.value = true
  toolSteps.value = []
  tokensText.value = ''
  circuitMessage.value = ''
  httpError.value = ''
  degradedBanner.value = ''
  meta.value = { cached: false, mock: false }

  try {
    await diagnoseStream(
      { submissionId: props.submissionId, userQuestion: question.value },
      {
        signal: abortCtrl.signal,
        onHttpError(err) {
          if (err.code === 50301 || err.status === 503) {
            circuitMessage.value = 'AI 服务暂时不可用，核心判题功能不受影响，请稍后重试。'
          } else {
            httpError.value = `${err.message || '诊断请求失败'} (code: ${err.code || err.status})`
          }
        },
        onEvent(eventType, data) {
          if (eventType === 'tool_call') {
            toolSteps.value.push({ tool: data.tool, args: data.args, summary: '' })
          } else if (eventType === 'tool_result') {
            const pending = [...toolSteps.value].reverse().find((s) => s.tool === data.tool && !s.summary)
            if (pending) {
              pending.summary = data.summary
            } else {
              toolSteps.value.push({ tool: data.tool, args: null, summary: data.summary })
            }
          } else if (eventType === 'token') {
            tokensText.value += data.content || ''
          } else if (eventType === 'error') {
            degradedBanner.value = '模型响应超时，已展示基础诊断分析。'
          } else if (eventType === 'done') {
            meta.value = { cached: Boolean(data.cached), mock: Boolean(data.mock) }
          }
        },
      }
    )
  } catch (err) {
    if (err.name !== 'AbortError') {
      httpError.value = err.message || '连接中断'
    }
  } finally {
    running.value = false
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
  width: 560px;
  max-width: 96vw;
  height: 100%;
  background: var(--surface);
  padding: 18px;
  display: flex;
  flex-direction: column;
  box-shadow: -4px 0 24px rgba(0, 0, 0, 0.12);
}
.q-input {
  flex: 1;
  padding: 7px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 14px;
}
.tool-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  background: #ffffff;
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
