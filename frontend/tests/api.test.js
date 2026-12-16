import { test, afterEach } from 'node:test'
import assert from 'node:assert/strict'
import { api, validateEval, validateReport, validDialogMean, percent, score } from '../src/lib/api.js'
const originalFetch = globalThis.fetch
afterEach(() => { globalThis.fetch = originalFetch })

test('failed Judge placeholders are excluded from means', () => {
  const rows = [
    {test_id:'intent_recognition',scores:{accuracy:1}},
    {test_id:'dialog_0',scores:{accuracy:0.5},metadata:{judge_failed:true}},
    {test_id:'dialog_1',scores:{accuracy:0.8},metadata:{judge_failed:false}}
  ]
  assert.equal(validDialogMean(rows,'accuracy'),0.8)
  assert.equal(validDialogMean(rows.slice(0,2),'accuracy'),null)
  assert.equal(percent(null),'—')
  assert.equal(score(null),'—')
})
test('reject malformed eval requests before spending model credits', () => {
  for (const value of [null,{}, {intent_cases:[],dialog_cases:[]}, {intent_cases:[null],dialog_cases:[]}, {intent_cases:[],dialog_cases:[{question:'hi',turns:[]}]}]) assert.throws(() => validateEval(value))
  assert.doesNotThrow(() => validateEval({intent_cases:[],dialog_cases:[{turns:['hi','help']}]}))
})
test('reject malformed report imports', () => {
  for (const value of [null,{}, {results:[null]}, {results:[{}]}]) assert.throws(() => validateReport(value))
  assert.deepEqual(validateReport({results:[]}),{results:[]})
})
test('chat serializes snake_case API contract under same origin proxy', async () => {
  globalThis.fetch = async (url,opts) => {
    assert.equal(url,'/api/python/chat')
    assert.equal(opts.method,'POST')
    assert.deepEqual(JSON.parse(opts.body),{message:'你好',user_id:'u',conv_id:'c'})
    return new Response(JSON.stringify({response:'你好',request_id:'r'}))
  }
  assert.equal((await api('/chat',{method:'POST',body:{message:'你好',user_id:'u',conv_id:'c'}})).request_id,'r')
})
test('multipart upload lets browser generate boundary', async () => {
  const body = new FormData()
  body.append('file', new Blob(['hello']), 'test.txt')
  globalThis.fetch = async (_url,opts) => {
    assert.equal(opts.body,body)
    assert.deepEqual(opts.headers,{})
    return new Response('{"added_chunks":1}')
  }
  assert.equal((await api('/knowledge/upload',{method:'POST',body})).added_chunks,1)
})
test('HTTP errors and non-JSON proxy errors remain actionable', async () => {
  globalThis.fetch = async () => new Response('{"detail":"模型未配置"}',{status:503})
  await assert.rejects(api('/chat'),/模型未配置/)
  globalThis.fetch = async () => new Response('<html>Bad gateway</html>',{status:502})
  await assert.rejects(api('/health'),/非 JSON.*502/)
})
test('timeouts explain that server may still be processing', async () => {
  globalThis.fetch = async (_url,opts) => new Promise((_resolve,reject) => {
    opts.signal.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')))
  })
  await assert.rejects(api('/eval/run',{timeout:10}),/服务端可能仍在处理/)
})
