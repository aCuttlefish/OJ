<template>
  <div class="modal-mask" @click.self="!importing && $emit('close')">
    <div class="card modal-box">
      <div class="modal-head">
        <div>
          <strong style="font-size:17px">批量导入题目</strong>
          <div style="font-size:12px;color:var(--muted)">
            支持上传 .json 题包或包含多个子目录（problem.json + .in/.out/.ans）的 .zip 题包
          </div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn btn-sm" :disabled="importing" @click="downloadTemplate">
            下载 JSON 模板
          </button>
          <button type="button" class="btn btn-sm btn-primary" :disabled="importing || loadingPack" @click="loadHot100Pack">
            {{ loadingPack ? '加载中...' : '载入 LeetCode Hot 100（94 题）' }}
          </button>
          <button type="button" class="btn btn-sm" :disabled="importing" @click="$emit('close')">关闭</button>
        </div>
      </div>

      <div style="display:flex;align-items:center;gap:10px;margin-bottom:12px;flex-wrap:wrap">
        <button type="button" class="btn btn-primary" :disabled="importing" @click="triggerFile">
          选择 .json / .zip 题包
        </button>
        <input ref="fileInputRef" type="file" accept=".json,.zip" hidden @change="onFileSelected" />
        <span style="font-size:12.5px;color:var(--muted)">
          {{ sourceLabel || '请选择 .json 或 .zip 题包文件' }}
        </span>
      </div>

      <div v-if="errorMsg" class="alert-error" style="margin-bottom:10px">{{ errorMsg }}</div>
      <div v-if="warnings.length > 0" class="alert-warn" style="margin-bottom:10px">
        <div style="font-weight:600;margin-bottom:4px">解析提示（{{ warnings.length }}）：</div>
        <ul style="margin:0;padding-left:18px;font-size:12.5px">
          <li v-for="(w, idx) in warnings.slice(0, 8)" :key="idx">{{ w }}</li>
        </ul>
      </div>

      <!-- 导入进度条 -->
      <div v-if="progress.total > 0" class="progress-box">
        <div style="display:flex;justify-content:space-between;font-size:13px;margin-bottom:6px">
          <span>
            导入进度：<strong>{{ progress.done }} / {{ progress.total }}</strong>
          </span>
          <span>
            成功 <strong style="color:var(--ac)">{{ progress.success }}</strong> ·
            失败 <strong style="color:var(--wa)">{{ progress.failed }}</strong>
          </span>
        </div>
        <div class="progress-track">
          <div
            class="progress-fill primary"
            :style="{ width: `${Math.round((progress.done / progress.total) * 100)}%` }"
          ></div>
        </div>
      </div>

      <!-- 预览表格 -->
      <div v-if="items.length > 0" class="table-wrap">
        <table class="preview-table">
          <thead>
            <tr>
              <th style="width:36px">
                <input
                  type="checkbox"
                  :checked="allValidSelected"
                  :disabled="importing || validCount === 0"
                  @change="toggleAll"
                />
              </th>
              <th>题目名称</th>
              <th style="width:82px">难度</th>
              <th style="width:64px">样例</th>
              <th style="width:74px">测试点</th>
              <th style="width:180px">校验 / 导入状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(item, idx) in items" :key="idx">
              <td>
                <input
                  v-model="item.selected"
                  type="checkbox"
                  :disabled="importing || !item.valid || item.exists || item.importState === 'ok'"
                />
              </td>
              <td>
                <div style="font-weight:600">{{ item.title || item.sourceName }}</div>
                <div v-if="item.errors.length > 0" style="font-size:11.5px;color:#b91c1c">
                  {{ item.errors.join('；') }}
                </div>
              </td>
              <td>
                <span :class="['badge', `badge-${(item.difficulty || 'Easy').toLowerCase()}`]">
                  {{ item.difficulty }}
                </span>
              </td>
              <td>{{ item.samples.length }}</td>
              <td>{{ item.test_cases.length }}</td>
              <td>
                <span v-if="item.importState === 'pending'" class="badge" :style="item.exists ? 'background:#f1f5f9;color:#475569' : (item.valid ? 'background:#e0f2fe;color:#075985' : 'background:#fee2e2;color:#b91c1c')">
                  {{ item.exists ? '已存在（跳过）' : (item.valid ? '就绪' : '校验失败') }}
                </span>
                <span v-else-if="item.importState === 'running'" class="badge" style="background:#fef3c7;color:#92400e">
                  导入中...
                </span>
                <span v-else-if="item.importState === 'ok'" class="badge" style="background:#dcfce7;color:#166534">
                  成功 #{{ item.createdId }}
                </span>
                <span v-else class="badge" style="background:#fee2e2;color:#b91c1c" :title="item.importError">
                  失败：{{ item.importError }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-else class="empty-box">
        支持两种格式：<br />
        1. JSON 文件：顶层数组 <code>[{ title, difficulty, description, input_desc, output_desc, samples, test_cases }, ...]</code><br />
        2. ZIP 文件：根目录放 <code>problems.json</code>，或按子目录放 <code>problem.json</code> + 成对 <code>.in / .out(.ans)</code>
      </div>

      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:14px;padding-top:10px;border-top:1px solid var(--border);gap:8px;flex-wrap:wrap">
        <span style="font-size:12.5px;color:var(--muted)">
          已勾选 {{ selectedCount }} 题（共 {{ items.length }} 题，校验通过 {{ validCount }} 题）
        </span>
        <div style="display:flex;gap:8px">
          <button type="button" class="btn" :disabled="importing" @click="$emit('close')">
            {{ progress.done > 0 ? '完成' : '取消' }}
          </button>
          <button
            type="button"
            class="btn btn-primary"
            :disabled="importing || selectedCount === 0"
            @click="startImport"
          >
            {{ importing ? '正在导入...' : `开始导入 (${selectedCount})` }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import { createProblem } from '../api/client'
import { SAMPLE_BATCH_JSON } from '../utils/builtinProblemPack'
import { parseBatchProblemsFile, validateProblemDraft } from '../utils/testdataParser'

const props = defineProps({
  existingTitles: { type: Array, default: () => [] },
})
const emit = defineEmits(['close', 'imported'])

const fileInputRef = ref(null)
const sourceLabel = ref('')
const items = ref([])
const warnings = ref([])
const errorMsg = ref('')
const importing = ref(false)
const loadingPack = ref(false)
const progress = reactive({ done: 0, total: 0, success: 0, failed: 0 })

function normTitle(t) {
  return String(t || '').trim().toLowerCase().replace(/\s+/g, ' ')
}

const existingTitleSet = computed(() => new Set((props.existingTitles || []).map(normTitle)))

const validCount = computed(() => items.value.filter((it) => it.valid && !it.exists).length)
const selectedCount = computed(
  () => items.value.filter((it) => it.selected && it.valid && !it.exists && it.importState !== 'ok').length
)
const allValidSelected = computed(() => {
  const candidates = items.value.filter((it) => it.valid && !it.exists && it.importState !== 'ok')
  return candidates.length > 0 && candidates.every((it) => it.selected)
})

function resetProgress() {
  progress.done = 0
  progress.total = 0
  progress.success = 0
  progress.failed = 0
}

function hydrateItems(rawItems) {
  const existing = existingTitleSet.value
  items.value = rawItems.map((it) => {
    const exists = existing.has(normTitle(it.title))
    return {
      ...it,
      exists,
      selected: it.valid && !exists,
      importState: 'pending',
      createdId: null,
      importError: '',
    }
  })
  resetProgress()
}

function triggerFile() {
  fileInputRef.value?.click()
}

async function onFileSelected(e) {
  const file = e.target.files?.[0]
  e.target.value = ''
  if (!file) return
  errorMsg.value = ''
  warnings.value = []
  try {
    const res = await parseBatchProblemsFile(file)
    sourceLabel.value = `已加载：${file.name}`
    warnings.value = res.warnings || []
    hydrateItems(res.items || [])
  } catch (err) {
    errorMsg.value = err.message || '题包解析失败'
  }
}

async function loadHot100Pack() {
  loadingPack.value = true
  errorMsg.value = ''
  warnings.value = []
  try {
    const resp = await fetch('/data/hot100-problems.json')
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const list = await resp.json()
    if (!Array.isArray(list)) throw new Error('Hot 100 题包格式异常')
    const checked = list.map((raw, idx) => {
      const res = validateProblemDraft(raw)
      return {
        ...res.normalized,
        valid: res.valid,
        errors: res.errors,
        sourceName: `hot100#${idx + 13}`,
      }
    })
    const skipped = checked.filter((it) => existingTitleSet.value.has(normTitle(it.title))).length
    sourceLabel.value = `已加载：LeetCode Hot 100 补充包（共 ${checked.length} 题，已自动跳过 ${skipped} 道已存在题目）`
    hydrateItems(checked)
  } catch (err) {
    errorMsg.value = `加载 Hot 100 题包失败: ${err.message}`
  } finally {
    loadingPack.value = false
  }
}

function downloadTemplate() {
  const blob = new Blob([JSON.stringify(SAMPLE_BATCH_JSON, null, 2)], {
    type: 'application/json;charset=utf-8',
  })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'oj-problems-template.json'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

function toggleAll(e) {
  const checked = e.target.checked
  items.value.forEach((it) => {
    if (it.valid && !it.exists && it.importState !== 'ok') it.selected = checked
  })
}

async function startImport() {
  const queue = items.value.filter((it) => it.selected && it.valid && !it.exists && it.importState !== 'ok')
  if (queue.length === 0) return

  importing.value = true
  errorMsg.value = ''
  progress.done = 0
  progress.total = queue.length
  progress.success = 0
  progress.failed = 0

  for (const item of queue) {
    item.importState = 'running'
    try {
      const payload = {
        title: item.title,
        difficulty: item.difficulty,
        time_limit_ms: item.time_limit_ms,
        memory_limit_mb: item.memory_limit_mb,
        description: item.description,
        input_desc: item.input_desc,
        output_desc: item.output_desc,
        samples: item.samples,
        test_cases: item.test_cases,
      }
      const res = await createProblem(payload)
      item.importState = 'ok'
      item.createdId = res.id
      item.selected = false
      progress.success += 1
    } catch (err) {
      item.importState = 'error'
      item.importError = err.message || '请求失败'
      progress.failed += 1
    } finally {
      progress.done += 1
    }
  }

  importing.value = false
  if (progress.success > 0) {
    emit('imported', { success: progress.success, failed: progress.failed })
  }
}
</script>

<style scoped>
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 52;
  padding: 16px;
}
.modal-box {
  width: 820px;
  max-width: 96vw;
  max-height: 90vh;
  overflow-y: auto;
}
.modal-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 10px;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--border);
}
.progress-box {
  background: #f8fafc;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 12px;
}
.table-wrap {
  max-height: 360px;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.preview-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.preview-table th {
  position: sticky;
  top: 0;
  background: #f1f5f9;
  color: var(--muted);
  text-align: left;
  padding: 8px;
  border-bottom: 1px solid var(--border);
}
.preview-table td {
  padding: 9px 8px;
  border-bottom: 1px solid var(--border);
}
.empty-box {
  border: 1px dashed var(--border);
  border-radius: 8px;
  background: #f8fafc;
  padding: 22px 16px;
  font-size: 13px;
  color: var(--muted);
  line-height: 1.8;
}
.btn-sm {
  padding: 4px 10px;
  font-size: 12px;
}
</style>
