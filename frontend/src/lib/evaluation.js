import { validateEval } from './api.js'

const dimensions = ['relevance', 'accuracy', 'completeness', 'helpfulness']
const round = n => Math.round(n * 10000) / 10000
const mean = values => values.length ? round(values.reduce((a, b) => a + b, 0) / values.length) : null

export function describeSuite(suite) {
  validateEval(suite)
  return {
    intentCount: suite.intent_cases.length,
    labelCount: new Set(suite.intent_cases.map(c => c.expected_intent)).size,
    dialogCount: suite.dialog_cases.length,
    replyCount: suite.dialog_cases.reduce((n, c) => n + (Array.isArray(c.turns) ? c.turns.length : 1), 0)
  }
}

export function createEvalBatches(suite, { intentBatchSize = 12, runId = String(Date.now()) } = {}) {
  describeSuite(suite)
  if (!Number.isInteger(intentBatchSize) || intentBatchSize < 1) throw new Error('意图批次大小必须是正整数。')
  const batches = []
  for (let start = 0; start < suite.intent_cases.length; start += intentBatchSize) {
    const cases = suite.intent_cases.slice(start, start + intentBatchSize)
    batches.push({
      kind: 'intent', start, count: cases.length,
      label: `意图 ${start + 1}–${start + cases.length}`,
      payload: { intent_cases: cases.map(c => ({message: c.message, expected_intent: c.expected_intent})), dialog_cases: [] }
    })
  }
  suite.dialog_cases.forEach((c, index) => {
    const identity = `eval_${runId}_${index}`
    const dialog = Array.isArray(c.turns) ? {turns: [...c.turns]} : {question: c.question}
    batches.push({
      kind: 'dialog', start: index, count: c.turns?.length || 1,
      label: `对话 ${index + 1}/${suite.dialog_cases.length}（${c.turns?.length || 1} 轮）`,
      payload: { intent_cases: [], dialog_cases: [{...dialog, user_id: identity, conv_id: identity}] }
    })
  })
  return batches
}

function validateBatchResponse(report, batch) {
  if (!report || !Array.isArray(report.results)) throw new Error('服务未返回有效评测报告。')
  if (batch.kind === 'intent') {
    const aggregate = report.results.find(r => r.test_id === 'intent_recognition')
    const rows = aggregate?.metadata?.cases
    if (!Array.isArray(rows) || rows.length !== batch.count) throw new Error('意图结果数量与提交的样本不一致。')
    rows.forEach((r, i) => {
      const expected = batch.payload.intent_cases[i]
      if (r.message !== expected.message || r.expected !== expected.expected_intent || typeof r.predicted !== 'string') {
        throw new Error('意图结果与本批请求不匹配。')
      }
    })
  } else {
    const rows = report.results.filter(r => r.test_id?.startsWith('dialog_'))
    const c = batch.payload.dialog_cases[0]
    const questions = c.turns || [c.question]
    if (rows.length !== questions.length) throw new Error('回复结果数量与提交的对话轮数不一致。')
    rows.forEach((r, i) => {
      const expectedId = questions.length === 1 ? 'dialog_0' : `dialog_0_turn_${i}`
      if (r.test_id !== expectedId || r.metadata?.question !== questions[i] || typeof r.metadata?.response !== 'string') {
        throw new Error('回复结果与本批请求不匹配。')
      }
    })
  }
}

export function mergeEvalReports(records, suite, { complete = true, runId = '' } = {}) {
  const planned = describeSuite(suite)
  const intentRows = [], dialogRows = [], seen = new Set()
  for (const { batch, report } of records) {
    const key = `${batch.kind}:${batch.start}`
    if (seen.has(key)) throw new Error('检测到重复的批次结果。')
    seen.add(key)
    validateBatchResponse(report, batch)
    if (batch.kind === 'intent') {
      const rows = report.results.find(r => r.test_id === 'intent_recognition').metadata.cases
      rows.forEach((r, i) => intentRows.push({...r, case_id: suite.intent_cases[batch.start + i]?.case_id || `intent_${batch.start + i}`}))
    } else {
      const c = suite.dialog_cases[batch.start]
      for (const original of report.results) {
        if (!original.test_id?.startsWith('dialog_')) continue
        const r = structuredClone(original)
        r.test_id = r.test_id.replace(/^dialog_0(?=_|$)/, `dialog_${batch.start}`)
        r.metadata = {...r.metadata, case_id: c.case_id || `dialog_${batch.start}`, review_criteria: c.review_criteria || [], api_passed:Boolean(original.passed), response_empty:!r.metadata.response.trim()}
        if (!dimensions.every(k => typeof r.scores?.[k] === 'number' && Number.isFinite(r.scores[k]) && r.scores[k] >= 0 && r.scores[k] <= 1)) {
          r.metadata.judge_failed = true
          r.metadata.judge_error ||= '未取得完整有效的四维评分。'
        }
        if (r.metadata.judge_failed) {
          r.passed = false
          r.scores = Object.fromEntries([...dimensions, 'overall'].map(k => [k, null]))
        }
        // 空回复不能仅凭 Judge 高分通过；原始分数保留供诊断。
        if (r.metadata.response_empty) r.passed = false
        dialogRows.push(r)
      }
    }
  }
  if (complete && (intentRows.length !== planned.intentCount || dialogRows.length !== planned.replyCount)) {
    throw new Error('评测结果不完整，不能标记为全量完成。')
  }
  const results = [], avg_scores = {}, recommendations = []
  if (intentRows.length) {
    const labels = [...new Set(intentRows.flatMap(r => [r.expected, r.predicted]))].sort()
    const confusion = Object.fromEntries(labels.map(expected => [expected, Object.fromEntries(labels.map(predicted => [predicted, 0]))]))
    intentRows.forEach(r => confusion[r.expected][r.predicted]++)
    const perClass = Object.fromEntries(labels.map(label => {
      const tp = intentRows.filter(r => r.expected === label && r.predicted === label).length
      const support = intentRows.filter(r => r.expected === label).length
      const predicted = intentRows.filter(r => r.predicted === label).length
      const precision = predicted ? tp / predicted : 0
      const recall = support ? tp / support : 0
      return [label, {support, precision: round(precision), recall: round(recall), f1: precision + recall ? 2 * precision * recall / (precision + recall) : 0}]
    }))
    const correct = intentRows.filter(r => r.expected === r.predicted).length
    const accuracy = correct / intentRows.length
    const macroF1 = mean(Object.values(perClass).map(r => r.f1))
    Object.values(perClass).forEach(r => {r.f1 = round(r.f1)})
    avg_scores.intent_accuracy = round(accuracy)
    results.push({test_id:'intent_recognition', passed:accuracy >= 0.75,
      scores:{accuracy:round(accuracy), macro_f1:macroF1}, detail:`${correct}/${intentRows.length} 命中；按全部逐条结果重新计算。`,
      metadata:{total:intentRows.length, correct, cases:intentRows, per_class:perClass, confusion_matrix:confusion,
        llm_failure_markers:intentRows.filter(r => r.reasoning === 'LLM 失败').length}})
    if (accuracy < 0.9) recommendations.push('检查混淆矩阵和错误样本；本轮结果只反映固定合成评测集。')
  }
  results.push(...dialogRows)
  const valid = dialogRows.filter(r => !r.metadata.judge_failed)
  for (const key of dimensions) { if (valid.length) avg_scores[key] = mean(valid.map(r => r.scores[key])) }
  const failures = dialogRows.length - valid.length
  const emptyResponses = dialogRows.filter(r => r.metadata.response_empty).length
  if (emptyResponses) recommendations.push(`发现 ${emptyResponses} 条空回复，按硬性规则判为未通过；Judge 原始分数保留，其高分不代表回答有效。`)
  if (failures) recommendations.push(`Judge 失败 ${failures}/${dialogRows.length}：失败项不计入质量均分，但仍计入未通过结果。`)
  recommendations.push('合成样本与旧冒烟集不同；不将分批接口附带的历史回归提醒合并为性能退化结论。')
  recommendations.push('LLM 评分不是独立事实正确率；请按逐条 review_criteria 人工复核。')
  if (!complete) recommendations.unshift('这是未完成运行的部分结果，不能作为全量评测结论。')
  const passed = results.filter(r => r.passed).length
  return {timestamp:new Date().toISOString(), suite_id:suite.suite?.id || 'custom', run_id:runId, complete,
    planned, completed:{intentCount:intentRows.length, replyCount:dialogRows.length, batchCount:records.length},
    total:results.length, passed, pass_rate:results.length ? round(passed / results.length) : 0,
    judge_total:dialogRows.length, judge_failures:failures, valid_judge_count:valid.length,
    empty_response_count:emptyResponses, api_dialog_passed:dialogRows.filter(r => r.metadata.api_passed).length,
    avg_scores, regressions:[], recommendations, results}
}

export async function runBatchedEval(suite, {request, onProgress = () => {}, onBatch = async () => {}, runId = String(Date.now())} = {}) {
  const batches = createEvalBatches(suite, {runId})
  const records = []
  for (const [index, batch] of batches.entries()) {
    onProgress({completed:index, total:batches.length, label:batch.label})
    try {
      const report = await request(batch.payload)
      validateBatchResponse(report, batch)
      const record = {batch, report}
      await onBatch(record, index)
      records.push(record)
    } catch (cause) {
      const error = new Error(`第 ${index + 1}/${batches.length} 批（${batch.label}）未完成：${cause.message}。请核查服务端记录，未自动重试。`)
      error.partialReport = mergeEvalReports(records, suite, {complete:false, runId})
      throw error
    }
    onProgress({completed:index + 1, total:batches.length, label:batch.label})
  }
  return mergeEvalReports(records, suite, {runId})
}
