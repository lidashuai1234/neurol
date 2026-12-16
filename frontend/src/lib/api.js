const base = '/api/python'
// 同一标签页刷新后继续使用原访客凭据，医疗访客凭据仅发给会话和追踪接口。
function tabToken() {
  if (!globalThis.crypto?.getRandomValues) return ''
  const fresh = Array.from(crypto.getRandomValues(new Uint8Array(24)), n => n.toString(16).padStart(2, '0')).join('')
  try {
    const existing = sessionStorage.getItem('neurol.visitor')
    if (existing && /^[a-f0-9]{48}$/.test(existing)) return existing
    sessionStorage.setItem('neurol.visitor', fresh)
  } catch { /* 禁用标签页存储时仅本次页面有效。 */ }
  return fresh
}
const visitorToken = tabToken()
export async function api(path, { method = 'GET', body, timeout = 300000 } = {}) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)
  try {
    const form = body instanceof FormData
    const response = await fetch(base + path, {
      method, signal: controller.signal,
      headers: {
        ...(body && !form ? { 'Content-Type': 'application/json' } : {}),
        ...(visitorToken && /^\/(chat|conversations|trace)(\/|$)/.test(path) ? { 'X-Neurol-Session': visitorToken } : {}),
      },
      body: body ? (form ? body : JSON.stringify(body)) : undefined
    })
    const raw = await response.text()
    let data
    try { data = JSON.parse(raw) } catch { throw new Error(`服务返回了非 JSON 内容（HTTP ${response.status}），请检查后端及代理是否启动。`) }
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `请求失败（HTTP ${response.status}）：${JSON.stringify(data.detail || data)}`)
    return data
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('等待超时。服务端可能仍在处理，请先检查请求记录再重试。')
    if (error instanceof TypeError) throw new Error('无法连接服务，请检查网络或后端运行状态。')
    throw error
  } finally { clearTimeout(timer) }
}
export const percent = value => value == null || !Number.isFinite(Number(value)) ? '—' : `${(Number(value) * 100).toFixed(1)}%`
export const score = value => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(2)
export function validateEval(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('评测请求需要一个 JSON 对象。')
  const { intent_cases: intents, dialog_cases: dialogs } = value
  if (!Array.isArray(intents) || !Array.isArray(dialogs)) throw new Error('请同时填写 intent_cases 和 dialog_cases 数组；不测的类别使用 []。')
  if (!intents.length && !dialogs.length) throw new Error('至少添加一条评测用例。')
  if (intents.some(c => !c || typeof c.message !== 'string' || !c.message.trim() || typeof c.expected_intent !== 'string' || !c.expected_intent.trim())) throw new Error('每条意图用例需要 message 和 expected_intent。')
  if (dialogs.some(c => !c || !(Array.isArray(c.turns) ? c.turns.length && c.turns.every(t => typeof t === 'string' && t.trim()) : typeof c.question === 'string' && c.question.trim()))) throw new Error('每条对话需要非空 question 或非空 turns 数组。')
  return value
}
export function validateReport(value) {
  if (!value || !Array.isArray(value.results) || value.results.some(r => !r || typeof r.test_id !== 'string' || (r.metadata != null && (typeof r.metadata !== 'object' || Array.isArray(r.metadata))))) throw new Error('请选择含 results 数组的评测报告。')
  return value
}
export function validDialogMean(results, key) {
  const values = results.filter(r => r.test_id.startsWith('dialog_') && !r.metadata?.judge_failed)
    .map(r => r.scores?.[key]).filter(v => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1)
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null
}
export function downloadJson(name, data) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' }))
  const a = document.createElement('a'); a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
}
