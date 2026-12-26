<template>
  <div>
    <div style="margin-bottom:12px">
      <router-link to="/">← 返回题库列表</router-link>
    </div>

    <div v-if="loadError" class="alert-error">{{ loadError }}</div>
    <div v-else-if="!problem" class="card">加载题目详情中...</div>

    <div v-else class="split-grid">
      <!-- 左侧：LeetCode 风格 Tab（题目描述 / 提交记录） -->
      <section class="card" style="padding:0;overflow:hidden;display:flex;flex-direction:column">
        <div class="left-tabs">
          <button
            type="button"
            :class="['tab-btn', leftTab === 'desc' && 'tab-active']"
            @click="leftTab = 'desc'"
          >
            题目描述
          </button>
          <button
            type="button"
            :class="['tab-btn', leftTab === 'editorial' && 'tab-active']"
            @click="leftTab = 'editorial'"
          >
            题解
          </button>
          <button
            type="button"
            :class="['tab-btn', leftTab === 'history' && 'tab-active']"
            @click="leftTab = 'history'"
          >
            提交记录 ({{ history.length }})
          </button>
        </div>

        <div v-if="leftTab === 'desc'" style="padding:18px;overflow-y:auto">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:8px;flex-wrap:wrap">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
              <h2 style="margin:0;font-size:20px">#{{ problem.id }} {{ problem.title }}</h2>
              <span :class="['badge', `badge-${(problem.difficulty || 'Easy').toLowerCase()}`]">
                {{ problem.difficulty }}
              </span>
            </div>
            <div style="display:flex;align-items:center;gap:6px;position:relative">
              <button
                v-if="isAdmin"
                type="button"
                class="btn btn-sm"
                @click="showEditModal = true"
              >
                编辑题目
              </button>
              <button
                type="button"
                :class="['btn', 'btn-sm', inDefaultTodo && 'todo-btn-active']"
                @click="handleToggleTodo"
              >
                {{ inDefaultTodo ? '★ 已在待做' : '☆ 加入待做' }}
              </button>
              <button
                v-if="todoState.lists.length > 1"
                type="button"
                class="btn btn-sm"
                title="加入其他题单"
                @click="showListMenu = !showListMenu"
              >
                题单 ▾
              </button>
              <div v-if="showListMenu" class="list-popover">
                <button
                  v-for="l in todoState.lists"
                  :key="l.id"
                  type="button"
                  class="popover-item"
                  @click="handleToggleInList(l.id)"
                >
                  <span>{{ isProblemInList(l.id, problem.id) ? '✓' : '＋' }} {{ l.name }}</span>
                </button>
              </div>
            </div>
          </div>
          <div style="font-size:13px;color:var(--muted);margin-bottom:14px">
            时间限制: {{ problem.time_limit_ms }} ms · 内存限制: {{ problem.memory_limit_mb }} MB
          </div>

          <h4>题目描述</h4>
          <div class="markdown-body" v-html="renderMarkdown(problem.description)"></div>

          <h4>输入格式</h4>
          <div class="markdown-body" v-html="renderMarkdown(problem.input_desc)"></div>

          <h4>输出格式</h4>
          <div class="markdown-body" v-html="renderMarkdown(problem.output_desc)"></div>

          <h4>样例</h4>
          <div v-if="!problem.samples || problem.samples.length === 0" style="font-size:13px;color:var(--muted)">
            暂无公开样例
          </div>
          <div v-for="(s, idx) in problem.samples || []" :key="idx" style="margin-bottom:12px">
            <div style="font-size:12px;color:var(--muted);font-weight:600;margin-bottom:4px">样例 {{ idx + 1 }}</div>
            <div class="sample-grid">
              <div class="sample-box">
                <div class="sample-head">
                  <span>输入</span>
                  <button type="button" class="copy-btn" @click="copySample(s.input, `in-${idx}`)">
                    {{ copiedKey === `in-${idx}` ? '已复制' : '复制' }}
                  </button>
                </div>
                <pre>{{ s.input }}</pre>
              </div>
              <div class="sample-box">
                <div class="sample-head">
                  <span>输出</span>
                  <button type="button" class="copy-btn" @click="copySample(s.output, `out-${idx}`)">
                    {{ copiedKey === `out-${idx}` ? '已复制' : '复制' }}
                  </button>
                </div>
                <pre>{{ s.output }}</pre>
              </div>
            </div>
          </div>
        </div>

        <div v-else-if="leftTab === 'editorial'" style="padding:18px;overflow-y:auto;display:flex;flex-direction:column;gap:12px">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <strong style="font-size:16px">题目题解</strong>
              <span v-if="editorial?.source === 'official'" class="badge" style="background:#dcfce7;color:#15803d">官方题解</span>
              <span v-else-if="editorial?.source === 'custom'" class="badge" style="background:#dbeafe;color:#1d4ed8">本地自定义</span>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button
                v-if="editorial?.source === 'custom' && editorial?.hasOfficial"
                type="button"
                class="btn btn-sm"
                @click="handleResetOfficialEditorial"
              >
                恢复官方题解
              </button>
              <button type="button" class="btn btn-sm" @click="toggleEditorialEditor">
                {{ editingEditorial ? '取消编辑' : (editorial ? '编辑 / 补充笔记' : '+ 编写本地题解') }}
              </button>
            </div>
          </div>

          <!-- 本地题解编辑表单 -->
          <form v-if="editingEditorial" @submit.prevent="handleSaveEditorial" class="ed-form">
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
              <label class="ed-label">
                时间复杂度
                <input v-model="edForm.time" class="ed-input" placeholder="如：O(N log N)" />
              </label>
              <label class="ed-label">
                空间复杂度
                <input v-model="edForm.space" class="ed-input" placeholder="如：O(N)" />
              </label>
            </div>
            <label class="ed-label">
              思路分析（支持 Markdown）
              <textarea v-model="edForm.approach" rows="5" class="ed-input" placeholder="写下你的解题思路、易错点与复杂度分析..."></textarea>
            </label>
            <label class="ed-label">
              C++ 参考代码
              <textarea v-model="edForm.cpp" rows="5" class="ed-input mono" placeholder="#include <bits/stdc++.h>..."></textarea>
            </label>
            <label class="ed-label">
              Python 参考代码
              <textarea v-model="edForm.python" rows="5" class="ed-input mono" placeholder="import sys..."></textarea>
            </label>
            <div style="display:flex;justify-content:flex-end;gap:8px">
              <button type="button" class="btn btn-sm" @click="editingEditorial = false">取消</button>
              <button type="submit" class="btn btn-sm btn-primary">保存到本地</button>
            </div>
            <div style="font-size:11.5px;color:var(--muted)">
              仅保存在本地，可随时恢复官方题解。
            </div>
          </form>

          <template v-else-if="editorial">
            <div v-if="editorial.complexity?.time || editorial.complexity?.space" style="display:flex;gap:8px;flex-wrap:wrap">
              <span v-if="editorial.complexity?.time" class="badge" style="background:#f1f5f9;color:#334155">
                时间复杂度：{{ editorial.complexity.time }}
              </span>
              <span v-if="editorial.complexity?.space" class="badge" style="background:#f1f5f9;color:#334155">
                空间复杂度：{{ editorial.complexity.space }}
              </span>
            </div>

            <div class="markdown-body" v-html="renderMarkdown(editorial.approach)"></div>

            <div v-if="editorial.code.cpp || editorial.code.python" class="ed-code-card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">
                <div style="display:flex;gap:6px">
                  <button
                    v-if="editorial.code.cpp"
                    type="button"
                    :class="['btn', 'btn-sm', edLang === 'cpp' && 'btn-primary']"
                    @click="edLang = 'cpp'"
                  >
                    C++
                  </button>
                  <button
                    v-if="editorial.code.python"
                    type="button"
                    :class="['btn', 'btn-sm', edLang === 'python' && 'btn-primary']"
                    @click="edLang = 'python'"
                  >
                    Python
                  </button>
                </div>
                <div style="display:flex;gap:6px;flex-wrap:wrap">
                  <button type="button" class="btn btn-sm" @click="showEdCode = !showEdCode">
                    {{ showEdCode ? '收起代码' : '查看参考代码' }}
                  </button>
                  <button type="button" class="btn btn-sm" @click="copyEditorialCode">
                    {{ copiedKey === 'ed-code' ? '已复制' : '复制代码' }}
                  </button>
                  <button type="button" class="btn btn-sm btn-primary" @click="applyEditorialCode">
                    一键填入编辑器
                  </button>
                </div>
              </div>
              <pre v-if="showEdCode" class="ed-code-pre"><code>{{ activeEditorialCode }}</code></pre>
            </div>
          </template>

          <div v-else style="color:var(--muted);font-size:13.5px;padding:24px 0;text-align:center;line-height:1.8">
            该题暂无官方题解。<br />
            可以点击右上角「+ 编写本地题解」记录你的思路和参考代码。
          </div>
        </div>

        <div v-else style="padding:18px;overflow-y:auto">
          <div v-if="!currentUser" style="color:var(--muted);font-size:14px;padding:16px 0">
            请先
            <button type="button" class="btn btn-sm btn-primary" style="margin:0 4px" @click="emit('require-login')">
              登录
            </button>
            后查看本题提交记录
          </div>
          <div v-else-if="history.length === 0" style="color:var(--muted);font-size:14px;padding:16px 0">
            暂无本题提交记录
          </div>
          <table v-else class="hist-table">
            <thead>
              <tr>
                <th>提交 ID</th>
                <th>状态</th>
                <th>语言</th>
                <th>耗时</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in history"
                :key="item.id"
                class="hist-row"
                @click="viewingSubmissionId = item.id"
              >
                <td>#{{ item.id }}</td>
                <td><span :class="['status-pill', `status-${item.status}`]">{{ item.status }}</span></td>
                <td>{{ item.language }}</td>
                <td>{{ item.time_ms }} ms</td>
                <td @click.stop>
                  <button
                    v-if="canDiagnose(item.status)"
                    type="button"
                    class="btn btn-sm"
                    @click="openDiagnose(item.id)"
                  >
                    {{ item.status === 'AC' ? '优化' : '诊断' }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- 右侧：代码编辑器与判题结果区 -->
      <section style="display:flex;flex-direction:column;gap:14px">
        <div class="card">
          <div class="editor-toolbar">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <label style="font-size:13px;font-weight:600">语言:</label>
              <select v-model="language" class="select">
                <option value="cpp">C++ (g++17)</option>
                <option value="python">Python 3</option>
              </select>
              <button type="button" class="btn btn-sm" @click="resetTemplate">重置模板</button>
            </div>
            <div style="display:flex;align-items:center;gap:6px">
              <button type="button" class="btn btn-sm" @click="changeFontSize(-1)" :disabled="editorFontSize <= 12">A-</button>
              <span style="font-size:12px;color:var(--muted);min-width:28px;text-align:center">{{ editorFontSize }}</span>
              <button type="button" class="btn btn-sm" @click="changeFontSize(1)" :disabled="editorFontSize >= 20">A+</button>
              <button type="button" class="btn btn-sm" @click="toggleDarkTheme">
                {{ editorDark ? '浅色' : '深色' }}
              </button>
            </div>
          </div>

          <CodeEditor
            v-model="code"
            :language="language"
            :dark="editorDark"
            :font-size="editorFontSize"
            @submit="handleSubmit"
          />

          <div v-if="submitError" class="alert-error" style="margin-top:10px">{{ submitError }}</div>
          <div v-if="aiHintMsg" class="alert-warn" style="margin-top:10px">{{ aiHintMsg }}</div>
          <div v-if="applyNotice" class="alert-success" style="margin-top:10px">{{ applyNotice }}</div>

          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;gap:8px;flex-wrap:wrap">
            <button type="button" class="btn btn-ai" @click="handleOpenAiAssistant">
              AI 调试助手
            </button>
            <button
              class="btn btn-primary"
              :disabled="submitting"
              title="Ctrl+Enter 快速提交"
              @click="handleSubmit"
            >
              {{ submitting ? '提交中...' : '提交判题' }}
            </button>
          </div>
        </div>

        <!-- 当前提交判题结果卡片 -->
        <div v-if="currentSubmission" class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <div style="display:flex;align-items:center;gap:10px">
              <strong>提交 #{{ currentSubmission.id || currentSubmission.submission_id }}</strong>
              <span :class="['status-pill', `status-${currentSubmission.status}`]">
                {{ currentSubmission.status }}
              </span>
            </div>
            <div style="display:flex;gap:8px">
              <button
                v-if="canDiagnose(currentSubmission.status)"
                class="btn btn-sm"
                @click="viewingSubmissionId = currentSubmission.id || currentSubmission.submission_id"
              >
                查看详情
              </button>
              <button
                v-if="canDiagnose(currentSubmission.status)"
                class="btn btn-ai"
                @click="openDiagnose(currentSubmission.id || currentSubmission.submission_id)"
              >
                {{ currentSubmission.status === 'AC' ? 'AI 代码优化' : 'AI Debug 诊断' }}
              </button>
            </div>
          </div>

          <div style="margin-top:10px">
            <div style="display:flex;justify-content:space-between;font-size:13px;color:var(--muted);margin-bottom:5px;flex-wrap:wrap;gap:6px">
              <span>
                通过测试点：<strong>{{ currentSubmission.passed_cases ?? 0 }} / {{ currentSubmission.total_cases ?? 0 }}</strong>
                <template v-if="currentSubmission.total_cases > 0">（{{ resultPassPercent }}%）</template>
              </span>
              <span>
                耗时: {{ currentSubmission.time_ms ?? 0 }} ms · 内存: {{ currentSubmission.memory_kb ?? 0 }} KB
              </span>
            </div>
            <div class="progress-track">
              <div
                :class="['progress-fill', resultProgressClass]"
                :style="{ width: `${resultPassPercent}%` }"
              ></div>
            </div>
          </div>

          <div v-if="currentSubmission.error_output" style="margin-top:10px">
            <div style="font-size:12px;font-weight:600">错误输出</div>
            <pre style="background:#fef2f2;border-color:#fecaca;color:#991b1b">{{ currentSubmission.error_output }}</pre>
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
      </section>
    </div>

    <SubmissionDetailModal
      v-if="viewingSubmissionId"
      :submission-id="viewingSubmissionId"
      @close="viewingSubmissionId = null"
      @load-code="onLoadFromSubmission"
      @diagnose="(id) => { viewingSubmissionId = null; openDiagnose(id) }"
    />

    <AiDiagnoseDrawer
      v-if="diagnoseSubmissionId"
      :submission-id="diagnoseSubmissionId"
      @close="diagnoseSubmissionId = null"
      @apply-code="onApplyAiCode"
    />

    <CreateProblemModal
      v-if="showEditModal && problem"
      :problem-id="problem.id"
      @close="showEditModal = false"
      @updated="onProblemUpdated"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { fetchProblem, fetchSubmission, fetchSubmissions, submitCode } from '../api/client'
import AiDiagnoseDrawer from '../components/AiDiagnoseDrawer.vue'
import CodeEditor from '../components/CodeEditor.vue'
import CreateProblemModal from '../components/CreateProblemModal.vue'
import SubmissionDetailModal from '../components/SubmissionDetailModal.vue'
import { deleteCustomEditorial, ensureHot100EditorialsLoaded, getEditorial, saveCustomEditorial } from '../utils/editorials'
import { renderMarkdown } from '../utils/markdown'
import { isInDefaultTodo, isProblemInList, todoState, toggleDefaultTodo, toggleProblemInList } from '../utils/todoStore'

const props = defineProps({
  currentUser: { type: Object, default: null },
})
const emit = defineEmits(['require-login'])

const STARTER_TEMPLATES = {
  cpp: `#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    // 在此编写解题代码

    return 0;
}
`,
  python: `import sys


def solve():
    data = sys.stdin.read().split()
    if not data:
        return
    # 在此编写解题代码


if __name__ == "__main__":
    solve()
`,
}

const route = useRoute()
const problem = ref(null)
const loadError = ref('')
const leftTab = ref('desc')
const copiedKey = ref('')
const language = ref('cpp')
const code = ref(STARTER_TEMPLATES.cpp)
const editorDark = ref(localStorage.getItem('oj_editor_dark') === '1')
const editorFontSize = ref(Number(localStorage.getItem('oj_editor_font_size')) || 13.5)

const submitting = ref(false)
const submitError = ref('')
const aiHintMsg = ref('')
const applyNotice = ref('')
const currentSubmission = ref(null)
const history = ref([])
const diagnoseSubmissionId = ref(null)
const viewingSubmissionId = ref(null)
const showEditModal = ref(false)
const showListMenu = ref(false)
const editorialTick = ref(0)
const edLang = ref('cpp')
const showEdCode = ref(true)
const editingEditorial = ref(false)
const edForm = ref({ time: '', space: '', approach: '', cpp: '', python: '' })

const isAdmin = computed(() => Boolean(props.currentUser && props.currentUser.role === 'admin'))
const inDefaultTodo = computed(() => (problem.value ? isInDefaultTodo(problem.value.id) : false))

const editorial = computed(() => {
  void editorialTick.value
  return problem.value ? getEditorial(problem.value) : null
})

const activeEditorialCode = computed(() => {
  if (!editorial.value) return ''
  if (edLang.value === 'python') return editorial.value.code.python || editorial.value.code.cpp || ''
  return editorial.value.code.cpp || editorial.value.code.python || ''
})

let pollTimer = null
let skipDraftLoadOnLangChange = false
const TERMINAL_STATES = new Set(['AC', 'WA', 'TLE', 'MLE', 'RE', 'CE', 'SE'])

function draftKey(pid, lang) {
  return `oj_draft_${pid}_${lang}`
}

function readDraft(pid, lang) {
  const saved = localStorage.getItem(draftKey(pid, lang))
  return saved !== null ? saved : (STARTER_TEMPLATES[lang] || '')
}

function saveDraft(pid, lang, text) {
  try {
    localStorage.setItem(draftKey(pid, lang), text)
  } catch {
    // ignore storage quota errors
  }
}

const resultPassPercent = computed(() => {
  if (!currentSubmission.value || !currentSubmission.value.total_cases) return 0
  return Math.round(((currentSubmission.value.passed_cases || 0) / currentSubmission.value.total_cases) * 100)
})

const resultProgressClass = computed(() => {
  const st = currentSubmission.value?.status
  if (st === 'AC') return 'ac'
  if (st === 'TLE' || st === 'MLE') return 'warn'
  if (st === 'PENDING' || st === 'JUDGING' || !st) return 'primary'
  return 'err'
})

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function canDiagnose(status) {
  return Boolean(status && TERMINAL_STATES.has(status))
}

function openDiagnose(id) {
  aiHintMsg.value = ''
  diagnoseSubmissionId.value = id
}

function handleOpenAiAssistant() {
  if (!props.currentUser) {
    emit('require-login')
    return
  }
  if (currentSubmission.value && canDiagnose(currentSubmission.value.status)) {
    openDiagnose(currentSubmission.value.id || currentSubmission.value.submission_id)
    return
  }
  const latestTerminal = history.value.find((item) => canDiagnose(item.status))
  if (latestTerminal) {
    openDiagnose(latestTerminal.id)
    return
  }
  aiHintMsg.value = '请先提交一次代码，判题完成后即可打开 AI 调试助手进行诊断或优化分析。'
}

function toggleDarkTheme() {
  editorDark.value = !editorDark.value
  localStorage.setItem('oj_editor_dark', editorDark.value ? '1' : '0')
}

function changeFontSize(delta) {
  const next = Math.min(20, Math.max(12, Math.round((editorFontSize.value + delta) * 2) / 2))
  editorFontSize.value = next
  localStorage.setItem('oj_editor_font_size', String(next))
}

async function copySample(text, key) {
  try {
    await navigator.clipboard.writeText(text)
    copiedKey.value = key
    setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = ''
    }, 1500)
  } catch {
    // ignore clipboard errors
  }
}

function resetTemplate() {
  const tpl = STARTER_TEMPLATES[language.value] || ''
  code.value = tpl
  saveDraft(route.params.id, language.value, tpl)
}

function handleToggleTodo() {
  if (!problem.value) return
  toggleDefaultTodo(problem.value.id)
}

function handleToggleInList(listId) {
  if (!problem.value) return
  toggleProblemInList(listId, problem.value.id)
  showListMenu.value = false
}

function toggleEditorialEditor() {
  if (editingEditorial.value) {
    editingEditorial.value = false
    return
  }
  const cur = editorial.value
  edForm.value = {
    time: cur?.complexity?.time || '',
    space: cur?.complexity?.space || '',
    approach: cur?.approach || '',
    cpp: cur?.code?.cpp || '',
    python: cur?.code?.python || '',
  }
  editingEditorial.value = true
}

function handleSaveEditorial() {
  if (!problem.value) return
  saveCustomEditorial(problem.value.id, {
    complexity: { time: edForm.value.time, space: edForm.value.space },
    approach: edForm.value.approach,
    code: { cpp: edForm.value.cpp, python: edForm.value.python },
  })
  editorialTick.value += 1
  editingEditorial.value = false
  applyNotice.value = '已保存本地题解'
  setTimeout(() => { applyNotice.value = '' }, 2500)
}

function handleResetOfficialEditorial() {
  if (!problem.value) return
  deleteCustomEditorial(problem.value.id)
  editorialTick.value += 1
  editingEditorial.value = false
  applyNotice.value = '已恢复官方题解'
  setTimeout(() => { applyNotice.value = '' }, 2500)
}

async function copyEditorialCode() {
  if (!activeEditorialCode.value) return
  await copySample(activeEditorialCode.value, 'ed-code')
}

function applyEditorialCode() {
  if (!activeEditorialCode.value) return
  const targetLang = edLang.value === 'python' && editorial.value?.code?.python
    ? 'python'
    : editorial.value?.code?.cpp
      ? 'cpp'
      : 'python'
  setEditorContent(targetLang, activeEditorialCode.value)
  applyNotice.value = `已将参考代码（${targetLang === 'cpp' ? 'C++' : 'Python'}）填入编辑器`
  setTimeout(() => { applyNotice.value = '' }, 3000)
}

function setEditorContent(lang, text) {
  const targetLang = lang === 'python' || lang === 'cpp' ? lang : language.value
  if (targetLang !== language.value) {
    saveDraft(route.params.id, language.value, code.value)
    skipDraftLoadOnLangChange = true
    language.value = targetLang
  }
  code.value = text
  saveDraft(route.params.id, targetLang, text)
}

function onLoadFromSubmission({ language: lang, code: subCode }) {
  viewingSubmissionId.value = null
  setEditorContent(lang, subCode)
  applyNotice.value = '已将历史提交代码载入编辑器'
  setTimeout(() => { applyNotice.value = '' }, 3000)
}

function onApplyAiCode({ language: lang, code: aiCode }) {
  diagnoseSubmissionId.value = null
  setEditorContent(lang || language.value, aiCode)
  applyNotice.value = '已将 AI 建议代码应用到编辑器'
  setTimeout(() => { applyNotice.value = '' }, 3000)
}

watch(code, (val) => {
  saveDraft(route.params.id, language.value, val)
})

watch(language, (newLang, oldLang) => {
  if (oldLang) {
    saveDraft(route.params.id, oldLang, code.value)
  }
  if (skipDraftLoadOnLangChange) {
    skipDraftLoadOnLangChange = false
    return
  }
  code.value = readDraft(route.params.id, newLang)
})

async function loadProblem() {
  loadError.value = ''
  try {
    problem.value = await fetchProblem(route.params.id)
    code.value = readDraft(route.params.id, language.value)
    if (props.currentUser) {
      await loadHistory()
    }
    const loadSubId = route.query.loadSubmission
    if (loadSubId && props.currentUser) {
      try {
        const sub = await fetchSubmission(loadSubId)
        if (sub && sub.code) {
          setEditorContent(sub.language, sub.code)
          applyNotice.value = `已载入提交 #${loadSubId} 的代码`
          setTimeout(() => { applyNotice.value = '' }, 3000)
        }
      } catch {
        // ignore unauthorized or missing query submission
      }
    }
  } catch (err) {
    loadError.value = err.message || '加载题目失败'
  }
}

async function onProblemUpdated() {
  showEditModal.value = false
  await loadProblem()
  applyNotice.value = '题目已更新'
  setTimeout(() => { applyNotice.value = '' }, 2500)
}

async function loadHistory() {
  try {
    const res = await fetchSubmissions(route.params.id, 1, 20)
    history.value = res.items || []
  } catch {
    // ignore unauthenticated history fetch
  }
}

async function handleSubmit() {
  if (submitting.value) return
  if (!props.currentUser) {
    emit('require-login')
    return
  }
  if (!code.value.trim()) {
    submitError.value = '代码不能为空'
    return
  }

  submitError.value = ''
  aiHintMsg.value = ''
  submitting.value = true
  stopPolling()

  try {
    const res = await submitCode(route.params.id, language.value, code.value)
    const subId = res.submission_id
    currentSubmission.value = { id: subId, status: res.status || 'PENDING', passed_cases: 0, total_cases: 0 }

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

watch(() => route.params.id, () => {
  stopPolling()
  currentSubmission.value = null
  leftTab.value = 'desc'
  editingEditorial.value = false
  showListMenu.value = false
  loadProblem()
})

onMounted(() => {
  ensureHot100EditorialsLoaded()
  loadProblem()
})
onUnmounted(stopPolling)
</script>

<style scoped>
.split-grid {
  display: grid;
  grid-template-columns: 1fr 1.12fr;
  gap: 16px;
  align-items: start;
}
@media (max-width: 960px) {
  .split-grid {
    grid-template-columns: 1fr;
  }
}
.left-tabs {
  display: flex;
  border-bottom: 1px solid var(--border);
  background: #f8fafc;
}
.tab-btn {
  border: none;
  background: transparent;
  padding: 11px 18px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--muted);
  cursor: pointer;
  border-bottom: 2px solid transparent;
}
.tab-btn:hover {
  color: var(--text);
}
.tab-active {
  color: var(--primary);
  background: #fff;
  border-bottom-color: var(--primary);
}
h4 {
  margin: 14px 0 4px;
  font-size: 14px;
}
.sample-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.sample-box pre {
  margin-top: 2px;
}
.sample-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: var(--muted);
}
.copy-btn {
  border: 1px solid var(--border);
  background: #fff;
  color: #475569;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 4px;
  cursor: pointer;
}
.copy-btn:hover {
  background: #f1f5f9;
  color: var(--text);
}
.editor-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
  gap: 8px;
  flex-wrap: wrap;
}
.select {
  padding: 5px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13.5px;
  background: #fff;
}
.btn-sm {
  padding: 4px 10px;
  font-size: 12px;
}
.hist-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.hist-table th {
  text-align: left;
  padding: 8px 6px;
  border-bottom: 2px solid var(--border);
  color: var(--muted);
}
.hist-table td {
  padding: 9px 6px;
  border-bottom: 1px solid var(--border);
}
.hist-row {
  cursor: pointer;
}
.hist-row:hover {
  background: #f8fafc;
}
.todo-btn-active {
  background: #fef3c7;
  border-color: #fcd34d;
  color: #b45309;
  font-weight: 600;
}
.list-popover {
  position: absolute;
  top: 100%;
  right: 0;
  margin-top: 4px;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.12);
  min-width: 150px;
  z-index: 20;
  padding: 4px;
  display: flex;
  flex-direction: column;
}
.popover-item {
  border: none;
  background: transparent;
  padding: 6px 10px;
  text-align: left;
  font-size: 13px;
  border-radius: 5px;
  cursor: pointer;
  color: var(--text);
}
.popover-item:hover {
  background: #f1f5f9;
}
.ed-code-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: #f8fafc;
}
.ed-code-pre {
  margin: 0;
  max-height: 360px;
  overflow: auto;
  background: #0f172a;
  color: #e2e8f0;
  border-color: #1e293b;
  font-size: 12.5px;
  line-height: 1.5;
}
.ed-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: #f8fafc;
}
.ed-label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text);
}
.ed-input {
  width: 100%;
  padding: 6px 9px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13px;
  font-family: inherit;
  resize: vertical;
  background: #fff;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12.5px;
}
</style>
