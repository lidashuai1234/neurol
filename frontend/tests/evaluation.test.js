import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describeSuite, createEvalBatches, mergeEvalReports, runBatchedEval } from '../src/lib/evaluation.js'

const suite = JSON.parse(readFileSync(new URL('../src/lib/eval-cases.json', import.meta.url), 'utf8'))
function response(batch, predictions) {
  if (batch.kind === 'intent') return {results:[{test_id:'intent_recognition', metadata:{cases:batch.payload.intent_cases.map((c,i) => ({message:c.message, expected:c.expected_intent, predicted:predictions?.[i] || c.expected_intent}))}}]}
  const c = batch.payload.dialog_cases[0], questions = c.turns || [c.question]
  return {results:questions.map((question,i) => ({test_id:questions.length === 1 ? 'dialog_0' : `dialog_0_turn_${i}`, passed:true, scores:{relevance:0.8,accuracy:0.8,completeness:0.8,helpfulness:0.8,overall:0.8}, metadata:{question,response:'测试回复',judge_failed:false}}))}
}

test('expanded suite covers all labels evenly and has unique samples and review criteria', () => {
  assert.deepEqual(describeSuite(suite), {intentCount:114,labelCount:19,dialogCount:24,replyCount:36})
  const labels = new Set(suite.intent_cases.map(c => c.expected_intent))
  for (const label of labels) assert.equal(suite.intent_cases.filter(c => c.expected_intent === label).length, 6)
  assert.equal(new Set(suite.intent_cases.map(c => c.message)).size, 114)
  assert.equal(new Set([...suite.intent_cases,...suite.dialog_cases].map(c => c.case_id)).size, 138)
  assert.ok(suite.dialog_cases.every(c => c.review_criteria.length > 0))
})

test('batches preserve multi-turn conversations, isolate identities, and omit human rubric from API', () => {
  const batches = createEvalBatches(suite,{runId:'one'}), second = createEvalBatches(suite,{runId:'two'})
  assert.equal(batches.length,34)
  assert.equal(batches[9].count,6)
  assert.equal(batches[33].count,3)
  const dialogs = batches.filter(b => b.kind === 'dialog').map(b => b.payload.dialog_cases[0])
  assert.equal(new Set(dialogs.map(c => c.user_id)).size,24)
  assert.notEqual(dialogs[0].conv_id,second[10].payload.dialog_cases[0].conv_id)
  assert.ok(dialogs.every(c => !('review_criteria' in c)))
  assert.deepEqual(dialogs[23].turns,suite.dialog_cases[23].turns)
})

test('aggregate accuracy and macro F1 are recomputed from cases, not averaged across unequal batches', () => {
  const small = {intent_cases:['a','a','a','b','b'].map((label,i) => ({message:`m${i}`,expected_intent:label})),dialog_cases:[]}
  const batches = createEvalBatches(small,{intentBatchSize:3})
  const records = batches.map((batch,i) => ({batch,report:response(batch,i === 0 ? ['a','a','b'] : ['b','b'])}))
  const r = mergeEvalReports(records,small)
  assert.equal(r.avg_scores.intent_accuracy,0.8)
  assert.equal(r.results[0].scores.macro_f1,0.8)
  assert.equal(r.results[0].metadata.confusion_matrix.a.b,1)
  assert.equal(r.total,1)
  assert.throws(() => mergeEvalReports(records.slice(0,1),small),/不完整/)
  assert.throws(() => mergeEvalReports([...records,records[0]],small),/重复/)
})

test('failed or invalid Judge scores never become quality scores and dialog IDs remain unique', () => {
  const small = {intent_cases:[],dialog_cases:[{question:'q1'},{turns:['q2','q3']}]}
  const records = createEvalBatches(small).map(batch => ({batch,report:response(batch)}))
  records[0].report.results[0].metadata.judge_failed = true
  records[1].report.results[1].scores.accuracy = null
  const r = mergeEvalReports(records,small)
  assert.equal(r.judge_failures,2)
  assert.equal(r.valid_judge_count,1)
  assert.equal(r.avg_scores.accuracy,0.8)
  assert.equal(r.results[0].scores.accuracy,null)
  assert.equal(r.results[0].passed,false)
  assert.deepEqual(r.results.map(x => x.test_id),['dialog_0','dialog_1_turn_0','dialog_1_turn_1'])
  assert.equal(r.pass_rate,0.3333)
})

test('network failure stops once, preserves completed batches, and never claims full completion', async () => {
  const small = {intent_cases:[],dialog_cases:[{question:'q1'},{question:'q2'},{question:'q3'}]}
  const batches = createEvalBatches(small)
  let calls = 0, saves = 0
  await assert.rejects(runBatchedEval(small,{request:async () => {
    calls++
    if (calls === 2) throw new Error('connection lost')
    return response(batches[0])
  }, onBatch:async () => {saves++}}), error => {
    assert.equal(error.partialReport.complete,false)
    assert.equal(error.partialReport.completed.replyCount,1)
    return true
  })
  assert.equal(calls,2)
  assert.equal(saves,1)
})

test('an empty answer cannot pass even when the Judge returns high scores', () => {
  const small = {intent_cases:[],dialog_cases:[{question:'summarize earlier amounts'}]}
  const batch = createEvalBatches(small)[0], report = response(batch)
  report.results[0].metadata.response = '  \n '
  const merged = mergeEvalReports([{batch,report}],small)
  assert.equal(merged.api_dialog_passed,1)
  assert.equal(merged.empty_response_count,1)
  assert.equal(merged.results[0].passed,false)
  assert.equal(merged.results[0].scores.overall,0.8)
  assert.equal(merged.judge_failures,0)
  assert.equal(merged.passed,0)
})

test('mismatched backend response is rejected before saving', async () => {
  const small = {intent_cases:[],dialog_cases:[{question:'q1'}]}
  const batch = createEvalBatches(small)[0], report = response(batch)
  report.results[0].metadata.question = 'wrong request'
  await assert.rejects(runBatchedEval(small,{request:async () => report}),/不匹配/)
})
