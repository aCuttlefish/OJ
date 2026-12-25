<template>
  <div ref="containerRef" class="cm-wrapper"></div>
</template>

<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import {
  drawSelection,
  dropCursor,
  EditorView,
  highlightActiveLine,
  highlightActiveLineGutter,
  highlightSpecialChars,
  keymap,
  lineNumbers,
} from '@codemirror/view'
import { Compartment, EditorSelection, EditorState, Prec } from '@codemirror/state'
import {
  bracketMatching,
  defaultHighlightStyle,
  indentUnit,
  syntaxHighlighting,
} from '@codemirror/language'
import {
  defaultKeymap,
  history,
  historyKeymap,
  indentLess,
  indentMore,
} from '@codemirror/commands'
import {
  autocompletion,
  closeBrackets,
  closeBracketsKeymap,
  completionKeymap,
  snippetCompletion,
} from '@codemirror/autocomplete'
import { highlightSelectionMatches, searchKeymap } from '@codemirror/search'
import { cpp, cppLanguage } from '@codemirror/lang-cpp'
import { python, pythonLanguage } from '@codemirror/lang-python'
import { oneDark } from '@codemirror/theme-one-dark'

const INDENT = '    '

const props = defineProps({
  modelValue: { type: String, default: '' },
  language: { type: String, default: 'cpp' },
  dark: { type: Boolean, default: false },
  fontSize: { type: Number, default: 13.5 },
})
const emit = defineEmits(['update:modelValue', 'submit'])

const containerRef = ref(null)
const languageCompartment = new Compartment()
const completionCompartment = new Compartment()
const themeCompartment = new Compartment()
const fontCompartment = new Compartment()

const cppOptions = [
  snippetCompletion('#include <bits/stdc++.h>', { label: '#include <bits/stdc++.h>', type: 'keyword', detail: '万能头文件' }),
  snippetCompletion('using namespace std;', { label: 'using namespace std;', type: 'keyword' }),
  snippetCompletion('ios::sync_with_stdio(false);\ncin.tie(nullptr);', { label: 'ios::sync_with_stdio(false);', type: 'snippet', detail: '快读优化' }),
  snippetCompletion('cin.tie(nullptr);', { label: 'cin.tie(nullptr);', type: 'snippet' }),
  snippetCompletion('int main() {\n    ${}\n    return 0;\n}', { label: 'int main()', type: 'snippet', detail: '主函数模板' }),
  snippetCompletion('vector<${int}> ${v};', { label: 'vector', type: 'type' }),
  snippetCompletion('unordered_map<${int}, ${int}> ${mp};', { label: 'unordered_map', type: 'type' }),
  snippetCompletion('unordered_set<${int}> ${st};', { label: 'unordered_set', type: 'type' }),
  snippetCompletion('priority_queue<${int}> ${pq};', { label: 'priority_queue', type: 'type' }),
  snippetCompletion('pair<${int}, ${int}> ${p};', { label: 'pair', type: 'type' }),
  snippetCompletion('long long ${x};', { label: 'long long', type: 'keyword' }),
  snippetCompletion('sort(${v}.begin(), ${v}.end());', { label: 'sort', type: 'function' }),
  snippetCompletion('lower_bound(${v}.begin(), ${v}.end(), ${target})', { label: 'lower_bound', type: 'function' }),
  snippetCompletion('upper_bound(${v}.begin(), ${v}.end(), ${target})', { label: 'upper_bound', type: 'function' }),
  snippetCompletion('push_back(${x})', { label: 'push_back', type: 'method' }),
  snippetCompletion('emplace_back(${x})', { label: 'emplace_back', type: 'method' }),
  snippetCompletion('for (int ${i} = 0; ${i} < ${n}; ++${i}) {\n    ${}\n}', { label: 'for', type: 'keyword', detail: 'for 循环' }),
  snippetCompletion('while (${cond}) {\n    ${}\n}', { label: 'while', type: 'keyword', detail: 'while 循环' }),
]

const pythonOptions = [
  snippetCompletion('import sys', { label: 'import sys', type: 'keyword' }),
  snippetCompletion('sys.stdin.readline()', { label: 'sys.stdin.readline()', type: 'function', detail: '读取一行' }),
  snippetCompletion('sys.stdin.read().split()', { label: 'sys.stdin.read().split()', type: 'function', detail: '读取全部词元' }),
  snippetCompletion('from collections import defaultdict, Counter, deque', { label: 'from collections import defaultdict, Counter, deque', type: 'keyword' }),
  snippetCompletion('import heapq', { label: 'import heapq', type: 'keyword', detail: '堆/优先队列' }),
  snippetCompletion('from bisect import bisect_left, bisect_right', { label: 'from bisect import bisect_left, bisect_right', type: 'keyword', detail: '二分查找' }),
  snippetCompletion('def solve():\n    ${pass}', { label: 'def solve():', type: 'snippet', detail: '解题函数模板' }),
  snippetCompletion('if __name__ == "__main__":\n    ${solve()}', { label: 'if __name__ == "__main__":', type: 'snippet', detail: '程序入口' }),
  snippetCompletion('enumerate(${iterable})', { label: 'enumerate', type: 'function' }),
  snippetCompletion('sorted(${iterable})', { label: 'sorted', type: 'function' }),
  snippetCompletion('range(${n})', { label: 'range', type: 'function' }),
  snippetCompletion('len(${obj})', { label: 'len', type: 'function' }),
]

function makeCompletionSource(options) {
  return (context) => {
    const word = context.matchBefore(/[#\w:]*/)
    if (!word) return null
    if (word.from === word.to && !context.explicit) return null
    return {
      from: word.from,
      options,
      validFor: /^[#\w:]*$/,
    }
  }
}

function getLangExtension(lang) {
  return lang === 'python' ? python() : cpp()
}

function getCompletionExtension(lang) {
  if (lang === 'python') {
    return pythonLanguage.data.of({ autocomplete: makeCompletionSource(pythonOptions) })
  }
  return cppLanguage.data.of({ autocomplete: makeCompletionSource(cppOptions) })
}

/**
 * Predictable, frustration-free Enter handler:
 * - Always keeps current line's exact leading whitespace (no parser surprises).
 * - Adds exactly 4 spaces after `{` (C++) or `:` (Python).
 * - Splits `{|}` cleanly into an indented middle line in C++.
 */
function handleSmartEnter(view) {
  const { state } = view
  const isPython = props.language === 'python'
  const changes = state.changeByRange((range) => {
    const line = state.doc.lineAt(range.from)
    const leadingMatch = line.text.match(/^[ \t]*/)
    const baseIndent = leadingMatch ? leadingMatch[0] : ''
    const before = state.sliceDoc(line.from, range.from).trimEnd()
    const afterChar = range.empty ? state.sliceDoc(range.to, Math.min(range.to + 1, state.doc.length)) : ''

    let insert = `\n${baseIndent}`
    let cursorOffset = insert.length

    if (!isPython && before.endsWith('{')) {
      if (afterChar === '}') {
        const middle = `\n${baseIndent}${INDENT}`
        insert = `${middle}\n${baseIndent}`
        cursorOffset = middle.length
      } else {
        insert = `\n${baseIndent}${INDENT}`
        cursorOffset = insert.length
      }
    } else if (isPython && before.endsWith(':')) {
      insert = `\n${baseIndent}${INDENT}`
      cursorOffset = insert.length
    }

    return {
      changes: { from: range.from, to: range.to, insert },
      range: EditorSelection.cursor(range.from + cursorOffset),
    }
  })

  view.dispatch(state.update(changes, { scrollIntoView: true, userEvent: 'input' }))
  return true
}

/**
 * Predictable 4-space Tab / Shift-Tab:
 * - Single cursor Tab inserts 4 spaces directly.
 * - Multi-line selection Tab or any Shift-Tab indents/outdents by 4 spaces.
 */
function handleTab(view) {
  const { state } = view
  const hasMultilineSelection = state.selection.ranges.some((r) => !r.empty)
  if (hasMultilineSelection) {
    return indentMore(view)
  }
  const changes = state.changeByRange((range) => ({
    changes: { from: range.from, to: range.to, insert: INDENT },
    range: EditorSelection.cursor(range.from + INDENT.length),
  }))
  view.dispatch(state.update(changes, { scrollIntoView: true, userEvent: 'input' }))
  return true
}

const lightTheme = EditorView.theme({
  '&': {
    backgroundColor: '#ffffff',
    border: '1px solid var(--border)',
    borderRadius: '6px',
    overflow: 'hidden',
  },
  '&.cm-focused': {
    outline: 'none',
    borderColor: 'var(--primary)',
    boxShadow: '0 0 0 2px rgba(37, 99, 235, 0.12)',
  },
  '.cm-gutters': {
    backgroundColor: '#f8fafc',
    color: '#94a3b8',
    borderRight: '1px solid var(--border)',
  },
})

const darkBaseTheme = [
  oneDark,
  EditorView.theme({
    '&': {
      border: '1px solid #334155',
      borderRadius: '6px',
      overflow: 'hidden',
    },
    '&.cm-focused': {
      outline: 'none',
      borderColor: '#60a5fa',
      boxShadow: '0 0 0 2px rgba(96, 165, 250, 0.2)',
    },
  }),
]

function getThemeExtension(dark) {
  return dark ? darkBaseTheme : lightTheme
}

function getFontExtension(size) {
  return EditorView.theme({
    '&': {
      fontSize: `${size}px`,
    },
    '.cm-scroller': {
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Courier New", monospace',
      lineHeight: '1.55',
      minHeight: '340px',
      maxHeight: '560px',
      overflow: 'auto',
    },
    '.cm-content': {
      padding: '8px 0',
    },
  })
}

let view = null

onMounted(() => {
  // Explicitly omit indentOnInput() so typing {, }, :, else never jerks the current line.
  const startState = EditorState.create({
    doc: props.modelValue,
    extensions: [
      lineNumbers(),
      highlightActiveLineGutter(),
      highlightSpecialChars(),
      history(),
      drawSelection(),
      dropCursor(),
      EditorState.tabSize.of(4),
      indentUnit.of(INDENT),
      syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
      bracketMatching(),
      closeBrackets(),
      autocompletion(),
      highlightActiveLine(),
      highlightSelectionMatches(),
      Prec.highest(
        keymap.of([
          {
            key: 'Mod-Enter',
            run: () => {
              emit('submit')
              return true
            },
          },
        ])
      ),
      Prec.high(
        keymap.of([
          { key: 'Enter', run: handleSmartEnter },
          { key: 'Tab', run: handleTab },
          { key: 'Shift-Tab', run: indentLess },
        ])
      ),
      keymap.of([
        ...closeBracketsKeymap,
        ...completionKeymap,
        ...searchKeymap,
        ...historyKeymap,
        ...defaultKeymap,
      ]),
      languageCompartment.of(getLangExtension(props.language)),
      completionCompartment.of(getCompletionExtension(props.language)),
      themeCompartment.of(getThemeExtension(props.dark)),
      fontCompartment.of(getFontExtension(props.fontSize)),
      EditorView.updateListener.of((update) => {
        if (update.docChanged) {
          emit('update:modelValue', update.state.doc.toString())
        }
      }),
    ],
  })

  view = new EditorView({
    state: startState,
    parent: containerRef.value,
  })
})

watch(() => props.language, (lang) => {
  if (!view) return
  view.dispatch({
    effects: [
      languageCompartment.reconfigure(getLangExtension(lang)),
      completionCompartment.reconfigure(getCompletionExtension(lang)),
    ],
  })
})

watch(() => props.dark, (dark) => {
  if (!view) return
  view.dispatch({
    effects: themeCompartment.reconfigure(getThemeExtension(dark)),
  })
})

watch(() => props.fontSize, (size) => {
  if (!view) return
  view.dispatch({
    effects: fontCompartment.reconfigure(getFontExtension(size)),
  })
})

watch(() => props.modelValue, (val) => {
  if (!view) return
  const current = view.state.doc.toString()
  if (val !== current) {
    view.dispatch({
      changes: { from: 0, to: current.length, insert: val },
    })
  }
})

onUnmounted(() => {
  if (view) {
    view.destroy()
    view = null
  }
})
</script>

<style scoped>
.cm-wrapper {
  width: 100%;
}
</style>
