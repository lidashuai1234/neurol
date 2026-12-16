import { readFile, readdir, writeFile, copyFile } from 'node:fs/promises'
import { constants } from 'node:fs'
import { resolve, join } from 'node:path'
import { mergeEvalReports } from '../src/lib/evaluation.js'

if (!process.argv[2]) throw new Error('请提供包含全部 batch-*.json 的结果目录。')
const directory = resolve(process.argv[2])
const read = async name => JSON.parse((await readFile(join(directory,name),'utf8')).replace(/^\uFEFF/,''))
const metadata = await read('run-metadata.json')
const suite = await read('request.json')
const names = (await readdir(directory)).filter(name => /^batch-\d+\.json$/.test(name)).sort()
const records = await Promise.all(names.map(read))
const report = mergeEvalReports(records,suite,{runId:metadata.run_id})
Object.assign(report,{endpoint:metadata.endpoint,dataset_sha256:metadata.dataset_sha256,
  aggregation_version:'batched-v2-empty-response-check', measurement_finished_at:metadata.finished_at,
  derivation:'从保存的原始批次重新统计，增加空回复硬检查；未重跑模型，未更改原始批次或 Judge 分数。'})
try {
  await copyFile(join(directory,'eval-result.json'),join(directory,'eval-result.previous-summary.json'),constants.COPYFILE_EXCL)
} catch (error) {
  if (!['ENOENT','EEXIST'].includes(error.code)) throw error
}
await writeFile(join(directory,'eval-result.json'),JSON.stringify(report,null,2)+'\n','utf8')
console.log(JSON.stringify({event:'merged_saved_batches',batches:records.length,empty_response_count:report.empty_response_count,
  api_dialog_passed:report.api_dialog_passed,passed:report.passed,total:report.total}))
