<template>
  <div class="modal-mask" @click.self="$emit('close')">
    <div class="card modal-box">
      <div class="modal-head">
        <div>
          <strong style="font-size:17px">{{ isEdit ? `编辑题目 #${problemId}` : '新建题目' }}</strong>
          <div style="font-size:12px;color:var(--muted)">
            {{ isEdit ? '修改题面、时空限制与评测测试点' : '填写题面信息并导入测试数据' }}
          </div>
        </div>
        <div style="display:flex;gap:8px">
          <button type="button" class="btn btn-sm" @click="$emit('close')">关闭</button>
        </div>
      </div>

      <div v-if="loadingProblem" style="padding:28px 0;text-align:center;color:var(--muted)">
        正在加载题目详情与测试点...
      </div>

      <form v-else @submit.prevent="submit" class="form-grid">
        <label class="field">
          <span class="label">题目标题 *</span>
          <input v-model="form.title" required maxlength="128" class="input" placeholder="如：Reverse String（反转字符串）" />
        </label>

        <div class="row-3">
          <label class="field">
            <span class="label">难度 *</span>
            <select v-model="form.difficulty" class="input">
              <option value="Easy">Easy</option>
              <option value="Medium">Medium</option>
              <option value="Hard">Hard</option>
            </select>
          </label>
          <label class="field">
            <span class="label">时间限制 (ms) *</span>
            <input v-model.number="form.time_limit_ms" type="number" min="100" max="60000" required class="input" />
          </label>
          <label class="field">
            <span class="label">内存限制 (MB) *</span>
            <input v-model.number="form.memory_limit_mb" type="number" min="16" max="4096" required class="input" />
          </label>
        </div>

        <label class="field">
          <span class="label">题目描述 (支持 Markdown) *</span>
          <textarea v-model="form.description" required rows="3" class="input" placeholder="清晰描述题意、约束与目标..."></textarea>
        </label>

        <div class="row-2">
          <label class="field">
            <span class="label">输入格式 *</span>
            <textarea v-model="form.input_desc" required rows="2" class="input" placeholder="说明标准输入格式..."></textarea>
          </label>
          <label class="field">
            <span class="label">输出格式 *</span>
            <textarea v-model="form.output_desc" required rows="2" class="input" placeholder="说明标准输出格式..."></textarea>
          </label>
        </div>

        <!-- 测试数据文件导入区（洛谷 / Hydro 风格） -->
        <div class="section">
          <div class="section-head">
            <div>
              <span class="label">评测测试点 *</span>
              <span class="muted-meta" style="margin-left:8px">
                共 {{ testCases.length }} 组 · {{ formatBytes(totalBytes) }}
              </span>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button type="button" class="btn btn-sm" @click="triggerZip">上传 .zip 测试数据包</button>
              <button type="button" class="btn btn-sm" @click="triggerLoose">多选 .in / .out(.ans)</button>
              <button type="button" class="btn btn-sm" @click="addManualCase">+ 手动添加</button>
              <button v-if="testCases.length > 0" type="button" class="btn btn-sm" @click="clearAllCases">清空</button>
            </div>
          </div>

          <input ref="zipInputRef" type="file" accept=".zip" hidden @change="onZipSelected" />
          <input ref="looseInputRef" type="file" accept=".in,.out,.ans" multiple hidden @change="onLooseSelected" />

          <div
            :class="['dropzone', isDragging && 'dropzone-active']"
            @dragover.prevent="isDragging = true"
            @dragleave.prevent="isDragging = false"
            @drop.prevent="onDrop"
          >
            拖拽 <strong>.zip 测试数据包</strong> 或成对的 <strong>.in / .out(.ans)</strong> 文件到此处自动配对（按自然数字顺序 1, 2, …, 10 排序）
          </div>

          <div v-if="totalBytes > 1024 * 1024" class="alert-warn">
            当前测试数据总大小超过 1 MB（{{ formatBytes(totalBytes) }}），请确认未超出服务端请求体限制。
          </div>

          <div v-if="parseWarnings.length > 0" class="alert-warn">
            <div style="font-weight:600;margin-bottom:4px">导入提示（{{ parseWarnings.length }}）：</div>
            <ul style="margin:0;padding-left:18px;font-size:12.5px">
              <li v-for="(w, idx) in parseWarnings.slice(0, 8)" :key="idx">{{ w }}</li>
              <li v-if="parseWarnings.length > 8">… 其余 {{ parseWarnings.length - 8 }} 条已省略</li>
            </ul>
          </div>

          <div v-if="testCases.length === 0" class="empty-hint">
            尚未添加测试点，可上传文件或点击「+ 手动添加」
          </div>

          <div v-else class="tc-table-wrap">
            <table class="tc-table">
              <thead>
                <tr>
                  <th style="width:40px">#</th>
                  <th style="width:120px">来源/名称</th>
                  <th>输入预览</th>
                  <th>输出预览</th>
                  <th style="width:68px">大小</th>
                  <th style="width:155px">操作</th>
                </tr>
              </thead>
              <tbody>
                <template v-for="(tc, idx) in testCases" :key="tc.uid">
                  <tr>
                    <td>{{ idx + 1 }}</td>
                    <td class="mono-sm" :title="tc.name">{{ tc.name }}</td>
                    <td class="preview-cell" :title="tc.input">{{ previewText(tc.input) }}</td>
                    <td class="preview-cell" :title="tc.output">{{ previewText(tc.output) }}</td>
                    <td class="muted-meta">{{ formatBytes(caseBytes(tc)) }}</td>
                    <td>
                      <div style="display:flex;gap:6px;flex-wrap:wrap">
                        <button type="button" class="link-btn" @click="setAsSample(tc)">设为样例</button>
                        <button type="button" class="link-btn" @click="toggleEdit(tc.uid)">
                          {{ editingUid === tc.uid ? '收起' : '编辑' }}
                        </button>
                        <button type="button" class="link-danger" @click="removeCase(idx)">删除</button>
                      </div>
                    </td>
                  </tr>
                  <tr v-if="editingUid === tc.uid" class="edit-row">
                    <td colspan="6">
                      <div class="row-2">
                        <label class="field">
                          <span class="muted-meta">输入 (stdin)</span>
                          <textarea v-model="tc.input" rows="3" class="input mono"></textarea>
                        </label>
                        <label class="field">
                          <span class="muted-meta">期望输出 (stdout)</span>
                          <textarea v-model="tc.output" rows="3" class="input mono"></textarea>
                        </label>
                      </div>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
        </div>

        <!-- 公开样例 -->
        <div class="section">
          <div class="section-head">
            <span class="label">公开样例</span>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button
                v-if="testCases.length > 0"
                type="button"
                class="btn btn-sm"
                @click="importFirstTwoSamples"
              >
                从测试点导入前 2 组为样例
              </button>
              <button type="button" class="btn btn-sm" @click="addSample">+ 添加样例</button>
            </div>
          </div>

          <div v-if="samples.length === 0" class="empty-hint">暂无公开样例</div>
          <div v-for="(s, idx) in samples" :key="`s-${idx}`" class="case-row">
            <div class="case-title">
              <span>样例 {{ idx + 1 }}</span>
              <button type="button" class="link-danger" @click="samples.splice(idx, 1)">删除</button>
            </div>
            <div class="row-2">
              <textarea v-model="s.input" rows="2" class="input mono" placeholder="输入 (stdin)"></textarea>
              <textarea v-model="s.output" rows="2" class="input mono" placeholder="期望输出 (stdout)"></textarea>
            </div>
          </div>
        </div>

        <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>

        <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:6px;border-top:1px solid var(--border)">
          <button type="button" class="btn" @click="$emit('close')">取消</button>
          <button type="submit" class="btn btn-primary" :disabled="submitting">
            {{ submitting ? (isEdit ? '保存中...' : '发布中...') : (isEdit ? '保存修改' : '确认发布') }}
          </button>
        </div>
      </form>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { createProblem, fetchAdminProblem, updateProblem } from '../api/client'
import {
  normalizeNewlines,
  parseLooseTestFiles,
  parseTestDataZip,
} from '../utils/testdataParser'

const props = defineProps({
  problemId: { type: Number, default: null },
})
const emit = defineEmits(['close', 'created', 'updated'])

const isEdit = computed(() => Boolean(props.problemId))
const loadingProblem = ref(false)

let uidSeed = 1
const makeUid = () => `tc-${uidSeed++}`

const zipInputRef = ref(null)
const looseInputRef = ref(null)
const isDragging = ref(false)
const submitting = ref(false)
const errorMsg = ref('')
const parseWarnings = ref([])
const editingUid = ref(null)

const form = reactive({
  title: '',
  difficulty: 'Easy',
  time_limit_ms: 2000,
  memory_limit_mb: 256,
  description: '',
  input_desc: '',
  output_desc: '',
})

const samples = ref([{ input: '', output: '' }])
const testCases = ref([])

const encoder = new TextEncoder()
function caseBytes(tc) {
  return encoder.encode(tc.input || '').length + encoder.encode(tc.output || '').length
}
function formatBytes(n) {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(2)} MB`
}
const totalBytes = computed(() => testCases.value.reduce((acc, tc) => acc + caseBytes(tc), 0))

function previewText(text) {
  const s = String(text ?? '').replace(/\n/g, ' ↵ ')
  if (!s.trim()) return '(空)'
  return s.length > 36 ? `${s.slice(0, 36)}…` : s
}

function triggerZip() {
  zipInputRef.value?.click()
}
function triggerLoose() {
  looseInputRef.value?.click()
}

function mergeImportedCases(result) {
  parseWarnings.value = result.warnings || []
  if (result.cases.length > 0) {
    const incoming = result.cases.map((c) => ({
      uid: makeUid(),
      name: c.name,
      input: c.input,
      output: c.output,
    }))
    testCases.value.push(...incoming)
  }
}

async function onZipSelected(e) {
  const file = e.target.files?.[0]
  e.target.value = ''
  if (!file) return
  errorMsg.value = ''
  try {
    const res = await parseTestDataZip(file)
    mergeImportedCases(res)
  } catch (err) {
    errorMsg.value = `解析 ZIP 失败: ${err.message}`
  }
}

async function onLooseSelected(e) {
  const files = e.target.files
  if (!files || files.length === 0) return
  errorMsg.value = ''
  try {
    const res = await parseLooseTestFiles(files)
    mergeImportedCases(res)
  } catch (err) {
    errorMsg.value = `解析测试文件失败: ${err.message}`
  } finally {
    e.target.value = ''
  }
}

async function onDrop(e) {
  isDragging.value = false
  const files = Array.from(e.dataTransfer?.files || [])
  if (files.length === 0) return
  errorMsg.value = ''
  try {
    if (files.length === 1 && files[0].name.toLowerCase().endsWith('.zip')) {
      mergeImportedCases(await parseTestDataZip(files[0]))
    } else {
      const zips = files.filter((f) => f.name.toLowerCase().endsWith('.zip'))
      const others = files.filter((f) => !f.name.toLowerCase().endsWith('.zip'))
      const warnings = []
      const cases = []
      for (const z of zips) {
        const res = await parseTestDataZip(z)
        cases.push(...res.cases)
        warnings.push(...res.warnings)
      }
      if (others.length > 0) {
        const res = await parseLooseTestFiles(others)
        cases.push(...res.cases)
        warnings.push(...res.warnings)
      }
      mergeImportedCases({ cases, warnings })
    }
  } catch (err) {
    errorMsg.value = `拖拽解析失败: ${err.message}`
  }
}

function addManualCase() {
  const item = {
    uid: makeUid(),
    name: `manual_${testCases.value.length + 1}`,
    input: '',
    output: '',
  }
  testCases.value.push(item)
  editingUid.value = item.uid
}

function toggleEdit(uid) {
  editingUid.value = editingUid.value === uid ? null : uid
}

function removeCase(idx) {
  const target = testCases.value[idx]
  if (target && editingUid.value === target.uid) editingUid.value = null
  testCases.value.splice(idx, 1)
}

function clearAllCases() {
  testCases.value = []
  parseWarnings.value = []
  editingUid.value = null
}

function addSample() {
  samples.value.push({ input: '', output: '' })
}

function setAsSample(tc) {
  samples.value.push({ input: tc.input, output: tc.output })
}

function importFirstTwoSamples() {
  const picked = testCases.value.slice(0, 2).map((tc) => ({ input: tc.input, output: tc.output }))
  if (picked.length > 0) samples.value = picked
}

async function submit() {
  errorMsg.value = ''
  if (!form.title.trim() || !form.description.trim() || !form.input_desc.trim() || !form.output_desc.trim()) {
    errorMsg.value = '请填写所有必填文本项'
    return
  }
  if (testCases.value.length === 0) {
    errorMsg.value = '至少需要 1 组评测测试点'
    return
  }

  submitting.value = true
  try {
    const payload = {
      title: form.title.trim(),
      difficulty: form.difficulty,
      time_limit_ms: Number(form.time_limit_ms) || 2000,
      memory_limit_mb: Number(form.memory_limit_mb) || 256,
      description: normalizeNewlines(form.description).trim(),
      input_desc: normalizeNewlines(form.input_desc).trim(),
      output_desc: normalizeNewlines(form.output_desc).trim(),
      samples: samples.value.map((s) => ({
        input: normalizeNewlines(s.input),
        output: normalizeNewlines(s.output),
      })),
      test_cases: testCases.value.map((tc) => ({
        input: normalizeNewlines(tc.input),
        output: normalizeNewlines(tc.output),
      })),
    }
    if (isEdit.value) {
      await updateProblem(props.problemId, payload)
      emit('updated', props.problemId)
    } else {
      const res = await createProblem(payload)
      emit('created', res.id)
    }
  } catch (err) {
    errorMsg.value = err.message || (isEdit.value ? '保存题目失败' : '发布题目失败')
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  if (!isEdit.value) return
  loadingProblem.value = true
  errorMsg.value = ''
  try {
    const p = await fetchAdminProblem(props.problemId)
    form.title = p.title || ''
    form.difficulty = p.difficulty || 'Easy'
    form.time_limit_ms = p.time_limit_ms || 2000
    form.memory_limit_mb = p.memory_limit_mb || 256
    form.description = p.description || ''
    form.input_desc = p.input_desc || ''
    form.output_desc = p.output_desc || ''
    samples.value = (p.samples || []).map((s) => ({ input: s.input ?? '', output: s.output ?? '' }))
    testCases.value = (p.test_cases || []).map((tc, i) => ({
      uid: makeUid(),
      name: `case_${i + 1}`,
      input: tc.input ?? '',
      output: tc.output ?? '',
    }))
  } catch (err) {
    errorMsg.value = err.message || '加载题目信息失败'
  } finally {
    loadingProblem.value = false
  }
})
</script>

<style scoped>
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 50;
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
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
  gap: 8px;
  flex-wrap: wrap;
}
.form-grid {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.muted-meta {
  font-size: 12px;
  color: var(--muted);
}
.row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.row-3 {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 10px;
}
@media (max-width: 640px) {
  .row-2, .row-3 { grid-template-columns: 1fr; }
}
.input {
  width: 100%;
  padding: 7px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13.5px;
  font-family: inherit;
  resize: vertical;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12.5px;
}
.mono-sm {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.section {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: #f8fafc;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.dropzone {
  border: 1.5px dashed #cbd5e1;
  border-radius: 8px;
  background: #fff;
  padding: 12px 14px;
  font-size: 12.5px;
  color: var(--muted);
  text-align: center;
  transition: all 0.15s ease;
}
.dropzone-active {
  border-color: var(--primary);
  background: #eff6ff;
  color: var(--primary);
}
.empty-hint {
  font-size: 12.5px;
  color: var(--muted);
  padding: 8px 0;
  text-align: center;
}
.tc-table-wrap {
  max-height: 260px;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: #fff;
}
.tc-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.tc-table th {
  position: sticky;
  top: 0;
  background: #f1f5f9;
  text-align: left;
  padding: 7px 8px;
  color: var(--muted);
  border-bottom: 1px solid var(--border);
}
.tc-table td {
  padding: 7px 8px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}
.preview-cell {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
  color: #334155;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.edit-row td {
  background: #f8fafc;
}
.case-row {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px;
}
.case-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 6px;
}
.btn-sm {
  padding: 4px 10px;
  font-size: 12px;
}
.link-btn {
  background: none;
  border: none;
  color: var(--primary);
  cursor: pointer;
  font-size: 12px;
  padding: 0;
}
.link-danger {
  background: none;
  border: none;
  color: #dc2626;
  cursor: pointer;
  font-size: 12px;
  padding: 0;
}
</style>
