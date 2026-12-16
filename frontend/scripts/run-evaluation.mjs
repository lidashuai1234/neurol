import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { resolve, join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createHash, randomUUID } from 'node:crypto'
import { runBatchedEval, describeSuite } from '../src/lib/evaluation.js'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const args = process.argv.slice(2)
const option = (name, fallback) => {
  const index = args.indexOf(name)
  return index >= 0 ? args[index + 1] : fallback
}
const baseUrl = option('--base-url', 'http://127.0.0.1:8088/api/python').replace(/\/$/, '')
const datasetPath = resolve(option('--dataset', join(root, 'src/lib/medical-eval-cases.json')))
const runId = `${new Date().toISOString().replace(/[:.]/g, '-')}-${randomUUID().slice(0,8)}`
const output = resolve(option('--output', join(root, '.local/evaluations', runId)))
const raw = await readFile(datasetPath, 'utf8')
const suite = JSON.parse(raw.replace(/^\uFEFF/, ''))
const planned = describeSuite(suite)
const metadata = {run_id:runId, started_at:new Date().toISOString(), endpoint:baseUrl, suite_id:suite.suite?.id,
  dataset_sha256:createHash('sha256').update(raw).digest('hex'), planned,
  note:'固定合成集；逐批真实调用服务，不自动重试；服务端接口会更新其现有评测基线，原始分批结果已保留。'}
await mkdir(output, {recursive:true})
const save = (name, data) => writeFile(join(output, name), JSON.stringify(data, null, 2) + '\n', 'utf8')
await save('request.json', suite)
await save('run-metadata.json', metadata)
console.log(JSON.stringify({event:'start', output, endpoint:baseUrl, ...planned}))
let batchStarted = 0
try {
  const healthResponse = await fetch(baseUrl + '/health', {signal:AbortSignal.timeout(15000)})
  if (!healthResponse.ok) throw new Error(`健康检查 HTTP ${healthResponse.status}`)
  const health = await healthResponse.json()
  await save('health-before.json', health)
  if (health.status !== 'ok') throw new Error('健康检查未返回 status=ok。')
  if (suite.suite?.id?.startsWith('neurol-') && health.mode !== 'medical') {
    throw new Error('医疗样本需要 Neurol 医疗模式，请检查 --base-url。')
  }
  if (planned.replyCount && health.judge_available === false) {
    throw new Error('服务端尚未配置 Judge 模型密钥。只测意图时请使用 dialog_cases 为空数组的数据集。')
  }
  const report = await runBatchedEval(suite, {
    runId,
    request: async payload => {
      batchStarted = Date.now()
      const response = await fetch(baseUrl + '/eval/run', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload), signal:AbortSignal.timeout(900000)
      })
      const text = await response.text()
      let data
      try { data = JSON.parse(text) } catch { throw new Error(`接口返回非 JSON（HTTP ${response.status}）`) }
      if (!response.ok) throw new Error(`HTTP ${response.status}: ${JSON.stringify(data.detail || data)}`)
      return data
    },
    onProgress: p => console.log(JSON.stringify({event:'progress', time:new Date().toISOString(), ...p})),
    onBatch: async (record, index) => {
      record.elapsed_ms = Date.now() - batchStarted
      await save(`batch-${String(index + 1).padStart(2,'0')}.json`, record)
      const rows = record.report.results
      const intent = rows.find(r => r.test_id === 'intent_recognition')
      console.log(JSON.stringify({event:'batch_saved', batch:index + 1, elapsed_ms:record.elapsed_ms,
        intent_correct:intent?.metadata?.correct, intent_total:intent?.metadata?.total,
        llm_failure_markers:intent?.metadata?.cases?.filter(r => r.reasoning === 'LLM 失败').length,
        judge_failures:record.report.judge_failures, total:record.report.total}))
    }
  })
  report.dataset_sha256 = metadata.dataset_sha256
  report.endpoint = baseUrl
  await save('eval-result.json', report)
  metadata.finished_at = new Date().toISOString()
  metadata.complete = true
  await save('run-metadata.json', metadata)
  console.log(JSON.stringify({event:'complete', output, avg_scores:report.avg_scores, judge_failures:report.judge_failures, judge_total:report.judge_total}))
} catch (error) {
  metadata.finished_at = new Date().toISOString()
  metadata.complete = false
  metadata.error = error.message
  if (error.partialReport) await save('eval-result.partial.json', {...error.partialReport, endpoint:baseUrl, dataset_sha256:metadata.dataset_sha256})
  await save('run-metadata.json', metadata)
  console.error(JSON.stringify({event:'incomplete', error:error.message, output}))
  process.exitCode = 1
}
