<template>
  <div class="drawer-mask" @click.self="handleClose">
    <aside class="drawer">
      <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border);padding-bottom:12px">
        <div>
          <strong style="font-size:16px">AI Debug Agent 诊断</strong>
          <div style="font-size:12px;color:var(--muted)">提交 #{{ submissionId }} · Function Calling 闭环验证</div>
        </div>
        <button class="btn" @click="handleClose">关闭</button>
      </div>

      <div style="display:flex;gap:8px;margin:12px 0">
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
          <div style="font-size:12px;font-weight:700;color:var(--muted)">Agent 工具调用过程</div>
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

        <!-- 流式文本正文 -->
        <div v-if="tokensText" class="card" style="background:#f8fafc">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
            <span style="font-size:12px;font-weight:700;color:var(--muted)">诊断与修复建议</span>
            <div style="display:flex;gap:6px">
              <span v-if="meta.cached" class="badge" style="background:#dbeafe;color:#1e40af">Redis 缓存命中</span>
              <span v-if="meta.mock" class="badge" style="background:#f3e8ff;color:#6b21a8">Mock 模式</span>
            </div>
          </div>
          <pre style="white-space:pre-wrap;background:transparent;border:none;padding:0;margin:0;font-family:inherit;font-size:14px">{{ tokensText }}</pre>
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
import { onMounted, onUnmounted, ref } from 'vue'
import { diagnoseStream } from '../api/client'

const props = defineProps({
  submissionId: { type: [Number, String], required: true },
})
const emit = defineEmits(['close'])

const question = ref('')
const running = ref(false)
const toolSteps = ref([])
const tokensText = ref('')
const circuitMessage = ref('')
const httpError = ref('')
const degradedBanner = ref('')
const meta = ref({ cached: false, mock: false })
let abortCtrl = null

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
            circuitMessage.value = `网关熔断器已触发（${err.code || 50301}）：AI 服务暂时不可用，主判题功能完全不受影响。${err.message ? ' 详情: ' + err.message : ''}`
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
            degradedBanner.value = `已降级（${data.code || 50302}）：${data.message || '大模型超时或限流，已展示基础规则分析。'}`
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
  z-index: 40;
}
.drawer {
  width: 520px;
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
</style>
