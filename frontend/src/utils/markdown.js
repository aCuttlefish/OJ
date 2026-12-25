import { marked } from 'marked'
import DOMPurify from 'dompurify'

marked.setOptions({
  gfm: true,
  breaks: true,
})

export function renderMarkdown(text) {
  if (!text) return ''
  const rawHtml = marked.parse(String(text))
  return DOMPurify.sanitize(rawHtml)
}

/**
 * Extract the last fenced code block from markdown text (for "apply code to editor").
 * @returns {{ language: string, code: string } | null}
 */
export function extractLastCodeBlock(text) {
  if (!text) return null
  const re = /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g
  let last = null
  let match
  while ((match = re.exec(String(text))) !== null) {
    const langTag = (match[1] || '').toLowerCase()
    const code = match[2]
    if (!code || !code.trim()) continue
    let language = ''
    if (['cpp', 'c++', 'cc', 'cxx', 'c'].includes(langTag)) {
      language = 'cpp'
    } else if (['python', 'py', 'python3'].includes(langTag)) {
      language = 'python'
    }
    last = { language, code }
  }
  return last
}
