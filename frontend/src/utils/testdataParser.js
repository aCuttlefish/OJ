import JSZip from 'jszip'

const VALID_DIFFICULTIES = new Set(['Easy', 'Medium', 'Hard'])
const IN_RE = /\.in$/i
const OUT_RE = /\.(out|ans)$/i

export function normalizeNewlines(text) {
  return String(text ?? '').replace(/\r\n/g, '\n').replace(/\r/g, '\n')
}

export function naturalCompare(a, b) {
  const sa = String(a || '')
  const sb = String(b || '')
  const re = /(\d+|\D+)/g
  const pa = sa.match(re) || []
  const pb = sb.match(re) || []
  const len = Math.max(pa.length, pb.length)
  for (let i = 0; i < len; i += 1) {
    if (i >= pa.length) return -1
    if (i >= pb.length) return 1
    const ta = pa[i]
    const tb = pb[i]
    const na = /^\d+$/.test(ta)
    const nb = /^\d+$/.test(tb)
    if (na && nb) {
      const diff = Number(ta) - Number(tb)
      if (diff !== 0) return diff
      if (ta.length !== tb.length) return ta.length - tb.length
    } else if (ta !== tb) {
      return ta.localeCompare(tb)
    }
  }
  return 0
}

function isIgnoredPath(path) {
  const normalized = String(path || '').replace(/\\/g, '/')
  if (!normalized || normalized.endsWith('/')) return true
  if (normalized.startsWith('__MACOSX/') || normalized.includes('/__MACOSX/')) return true
  const base = normalized.split('/').pop() || ''
  if (base.startsWith('.')) return true
  return false
}

function splitDirAndStem(path) {
  const normalized = String(path || '').replace(/\\/g, '/').replace(/^\.\//, '')
  const idx = normalized.lastIndexOf('/')
  const dir = idx >= 0 ? normalized.slice(0, idx) : ''
  const file = idx >= 0 ? normalized.slice(idx + 1) : normalized
  const dot = file.lastIndexOf('.')
  const stem = dot >= 0 ? file.slice(0, dot) : file
  const ext = dot >= 0 ? file.slice(dot + 1).toLowerCase() : ''
  return { dir, file, stem, ext, key: `${dir}::${stem}`.toLowerCase() }
}

/**
 * Pair `*.in` entries with matching `*.out` or `*.ans` entries in the same folder.
 * @param {Array<{ path: string, text: string }>} entries
 * @returns {{ cases: Array<{ name: string, input: string, output: string, bytes: number }>, warnings: string[] }}
 */
export function pairTestCaseEntries(entries) {
  const ins = new Map()
  const outs = new Map()
  const warnings = []

  for (const entry of entries || []) {
    if (isIgnoredPath(entry.path)) continue
    const info = splitDirAndStem(entry.path)
    const cleanText = normalizeNewlines(entry.text)
    if (IN_RE.test(info.file)) {
      if (ins.has(info.key)) {
        warnings.push(`重复输入文件已覆盖: ${entry.path}`)
      }
      ins.set(info.key, { ...info, path: entry.path, text: cleanText })
    } else if (OUT_RE.test(info.file)) {
      // Prefer .out over .ans if both exist for the same stem
      const existing = outs.get(info.key)
      if (!existing || (existing.ext === 'ans' && info.ext === 'out')) {
        outs.set(info.key, { ...info, path: entry.path, text: cleanText })
      } else {
        warnings.push(`重复输出文件已忽略: ${entry.path}`)
      }
    }
  }

  const allKeys = Array.from(new Set([...ins.keys(), ...outs.keys()]))
  const matched = []
  for (const key of allKeys) {
    const inItem = ins.get(key)
    const outItem = outs.get(key)
    if (inItem && outItem) {
      const name = inItem.dir ? `${inItem.dir}/${inItem.stem}` : inItem.stem
      const bytes = new TextEncoder().encode(inItem.text).length + new TextEncoder().encode(outItem.text).length
      matched.push({
        name,
        input: inItem.text,
        output: outItem.text,
        bytes,
      })
    } else if (inItem && !outItem) {
      warnings.push(`缺少对应输出文件(.out/.ans): ${inItem.path}`)
    } else if (!inItem && outItem) {
      warnings.push(`缺少对应输入文件(.in): ${outItem.path}`)
    }
  }

  matched.sort((a, b) => naturalCompare(a.name, b.name))
  return { cases: matched, warnings }
}

export async function parseTestDataZip(file) {
  const zip = await JSZip.loadAsync(await file.arrayBuffer())
  const entries = []
  const names = Object.keys(zip.files).sort(naturalCompare)
  for (const name of names) {
    const obj = zip.files[name]
    if (obj.dir || isIgnoredPath(name)) continue
    if (IN_RE.test(name) || OUT_RE.test(name)) {
      const text = await obj.async('string')
      entries.push({ path: name, text })
    }
  }
  const result = pairTestCaseEntries(entries)
  if (result.cases.length === 0) {
    result.warnings.unshift('压缩包中未识别到成对的 .in / .out(.ans) 测试数据文件')
  }
  return result
}

export async function parseLooseTestFiles(fileList) {
  const files = Array.from(fileList || [])
  const entries = []
  for (const f of files) {
    const path = f.webkitRelativePath || f.name
    if (isIgnoredPath(path)) continue
    if (IN_RE.test(path) || OUT_RE.test(path)) {
      const text = await f.text()
      entries.push({ path, text })
    }
  }
  const result = pairTestCaseEntries(entries)
  if (result.cases.length === 0) {
    result.warnings.unshift('未识别到成对的 .in / .out(.ans) 文件')
  }
  return result
}

export function normalizeProblemPayload(raw) {
  const samples = Array.isArray(raw?.samples)
    ? raw.samples.map((s) => ({
      input: normalizeNewlines(s?.input ?? ''),
      output: normalizeNewlines(s?.output ?? ''),
    }))
    : []

  const testCases = Array.isArray(raw?.test_cases)
    ? raw.test_cases.map((tc) => ({
      input: normalizeNewlines(tc?.input ?? ''),
      output: normalizeNewlines(tc?.output ?? ''),
    }))
    : []

  const diffRaw = String(raw?.difficulty ?? 'Easy').trim()
  const difficulty = VALID_DIFFICULTIES.has(diffRaw)
    ? diffRaw
    : diffRaw.toLowerCase() === 'medium'
      ? 'Medium'
      : diffRaw.toLowerCase() === 'hard'
        ? 'Hard'
        : diffRaw.toLowerCase() === 'easy'
          ? 'Easy'
          : diffRaw

  return {
    title: String(raw?.title ?? '').trim(),
    difficulty,
    time_limit_ms: Number(raw?.time_limit_ms ?? 2000),
    memory_limit_mb: Number(raw?.memory_limit_mb ?? 256),
    description: normalizeNewlines(raw?.description ?? '').trim(),
    input_desc: normalizeNewlines(raw?.input_desc ?? '').trim(),
    output_desc: normalizeNewlines(raw?.output_desc ?? '').trim(),
    samples,
    test_cases: testCases,
  }
}

export function validateProblemDraft(item) {
  const p = normalizeProblemPayload(item)
  const errors = []
  const titleLen = [...p.title].length
  if (!p.title || titleLen > 128) errors.push('标题必填且不超过 128 字符')
  if (!VALID_DIFFICULTIES.has(p.difficulty)) errors.push('难度需为 Easy / Medium / Hard')
  if (!p.description) errors.push('题目描述不能为空')
  if (!p.input_desc) errors.push('输入格式不能为空')
  if (!p.output_desc) errors.push('输出格式不能为空')
  if (!Number.isFinite(p.time_limit_ms) || p.time_limit_ms <= 0 || p.time_limit_ms > 2147483647) {
    errors.push('时间限制需为正整数 (ms)')
  }
  if (!Number.isFinite(p.memory_limit_mb) || p.memory_limit_mb <= 0 || p.memory_limit_mb > 2147483647) {
    errors.push('内存限制需为正整数 (MB)')
  }
  if (!Array.isArray(p.samples)) errors.push('samples 格式需为数组')
  if (!Array.isArray(p.test_cases) || p.test_cases.length === 0) {
    errors.push('至少需要 1 组评测测试点 (test_cases)')
  }
  return { normalized: p, valid: errors.length === 0, errors }
}

export async function parseBatchProblemsJsonText(text, sourceName = 'problems.json') {
  const parsed = JSON.parse(text)
  const list = Array.isArray(parsed)
    ? parsed
    : Array.isArray(parsed?.problems)
      ? parsed.problems
      : null
  if (!list) {
    throw new Error('JSON 顶层需为题目数组 [...]，或对象 { "problems": [...] }')
  }
  const items = list.map((raw, idx) => {
    const check = validateProblemDraft(raw)
    return {
      ...check.normalized,
      valid: check.valid,
      errors: check.errors,
      sourceName: `${sourceName}#${idx + 1}`,
    }
  })
  return { items, warnings: [] }
}

export async function parseBatchProblemsFile(file) {
  const name = String(file?.name || '').toLowerCase()
  if (name.endsWith('.json')) {
    return parseBatchProblemsJsonText(await file.text(), file.name)
  }

  if (name.endsWith('.zip')) {
    const zip = await JSZip.loadAsync(await file.arrayBuffer())
    const allPaths = Object.keys(zip.files)
      .filter((p) => !zip.files[p].dir && !isIgnoredPath(p))
      .sort(naturalCompare)

    // Mode 1: Single root problems.json
    const rootListFile = allPaths.find((p) => /^([^/]+\/)?problems\.json$/i.test(p))
    const perFolderFiles = allPaths.filter((p) => /(^|\/)problem\.json$/i.test(p))

    if (perFolderFiles.length === 0 && rootListFile) {
      const content = await zip.files[rootListFile].async('string')
      return parseBatchProblemsJsonText(content, rootListFile)
    }

    // Mode 2: Multi-folder pack (each folder has problem.json + optional .in/.out/.ans)
    if (perFolderFiles.length > 0) {
      const items = []
      const warnings = []
      for (const pPath of perFolderFiles) {
        const folder = pPath.includes('/') ? pPath.slice(0, pPath.lastIndexOf('/') + 1) : ''
        const folderLabel = folder ? folder.replace(/\/$/, '') : 'root'
        let rawObj
        try {
          rawObj = JSON.parse(await zip.files[pPath].async('string'))
        } catch (err) {
          items.push({
            title: folderLabel,
            difficulty: 'Easy',
            time_limit_ms: 2000,
            memory_limit_mb: 256,
            description: '',
            input_desc: '',
            output_desc: '',
            samples: [],
            test_cases: [],
            valid: false,
            errors: [`problem.json 解析失败: ${err.message}`],
            sourceName: folderLabel,
          })
          continue
        }

        // Collect paired testdata inside this folder if test_cases missing/empty
        let merged = { ...rawObj }
        if (!Array.isArray(rawObj.test_cases) || rawObj.test_cases.length === 0) {
          const folderEntries = []
          for (const candidate of allPaths) {
            if (!candidate.startsWith(folder)) continue
            if (IN_RE.test(candidate) || OUT_RE.test(candidate)) {
              const rel = candidate.slice(folder.length)
              folderEntries.push({ path: rel, text: await zip.files[candidate].async('string') })
            }
          }
          if (folderEntries.length > 0) {
            const paired = pairTestCaseEntries(folderEntries)
            merged.test_cases = paired.cases.map((c) => ({ input: c.input, output: c.output }))
            paired.warnings.forEach((w) => warnings.push(`[${folderLabel}] ${w}`))
          }
        }

        const check = validateProblemDraft(merged)
        items.push({
          ...check.normalized,
          valid: check.valid,
          errors: check.errors,
          sourceName: folderLabel,
        })
      }
      return { items, warnings }
    }

    throw new Error('ZIP 中未找到 problems.json 或各子目录下的 problem.json')
  }

  throw new Error('仅支持 .json 或 .zip 格式的题包文件')
}
