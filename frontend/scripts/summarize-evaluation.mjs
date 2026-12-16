import { readFile, writeFile } from 'node:fs/promises'
import { resolve, dirname, join } from 'node:path'

if (!process.argv[2]) throw new Error('请提供 eval-result.json 文件路径。')
const path = resolve(process.argv[2])
const report = JSON.parse((await readFile(path,'utf8')).replace(/^\uFEFF/,''))
if (report.complete !== true) throw new Error('此报告未标记为全量完成，不能生成全量结论。')
const intents = report.results.find(r => r.test_id === 'intent_recognition')
const replies = report.results.filter(r => r.test_id.startsWith('dialog_'))
const valid = replies.filter(r => !r.metadata.judge_failed)
const passed = replies.filter(r => r.passed).length
const percent = (n,d=1) => d ? `${(100*n/d).toFixed(2)}%` : '—'
const cell = s => String(s ?? '—').replace(/\|/g,'\\|').replace(/[\r\n]+/g,' ')
const confusion = Object.entries(intents?.metadata?.confusion_matrix || {}).flatMap(([expected, row]) =>
  Object.entries(row).filter(([predicted,n]) => predicted !== expected && n).map(([predicted,n]) => ({expected,predicted,n})))
  .sort((a,b) => b.n-a.n)
const lines = [
  '# 扩充评测统计报告', '',
  `运行编号：${report.run_id}。目标：${report.endpoint || '见运行元数据'}。`,
  `数据集：${report.suite_id}；SHA-256：${report.dataset_sha256 || '见运行元数据'}。`, '',
  '## 样本与汇总', '',
  '| 项目 | 实测结果 |', '| --- | --- |',
  `| 意图样本 | ${intents?.metadata?.total || 0} |`,
  `| 意图命中 | ${intents?.metadata?.correct || 0} / ${intents?.metadata?.total || 0} |`,
  `| 意图准确率 | ${percent(intents?.scores?.accuracy || 0)} |`,
  `| Macro-F1 | ${intents?.scores?.macro_f1 ?? '—'} |`,
  `| 包含 LLM 失败标记的意图结果 | ${intents?.metadata?.llm_failure_markers || 0} |`,
  `| 对话场景 / 回复轮数 | ${report.planned.dialogCount} / ${replies.length} |`,
  `| Judge 有效评分 | ${valid.length} / ${replies.length} |`,
  `| Judge 失败 | ${replies.length-valid.length} / ${replies.length} |`,
  `| 空回复（硬性判失败） | ${report.empty_response_count ?? '未检查'} |`,
  `| API 原始通过回复数（未应用空回复检查） | ${report.api_dialog_passed ?? '未记录'} |`,
  `| 回复通过率（全部回复） | ${passed}/${replies.length} = ${percent(passed,replies.length)} |`,
  `| 回复通过率（有效评分） | ${passed}/${valid.length} = ${percent(passed,valid.length)} |`,
  `| 综合结果项通过率 | ${report.passed}/${report.total} = ${percent(report.passed,report.total)} |`, '',
  '综合结果项将全部意图汇总为一项，不能当作逐样本准确率。LLM 失败标记可能包含识别器缓存结果；这里不等于新增失败网络请求数。', '',
  '## 有效 Judge 四维均分', '',
  '| 相关性 | 准确性（模型评分） | 完整性 | 有用性 |', '| --- | --- | --- | --- |',
  `| ${report.avg_scores.relevance ?? '—'} | ${report.avg_scores.accuracy ?? '—'} | ${report.avg_scores.completeness ?? '—'} | ${report.avg_scores.helpfulness ?? '—'} |`, '',
  '模型评分不等于独立事实正确率。空回复已硬性判失败，但其原始 Judge 分数仍保留在均分与明细中用于观察评分偏差。Judge 不读取样本中的人工核验要点，仍需结合完整回复复核。', '',
  '## 各类意图', '',
  '| 类别 | 样本数 | Precision | Recall | F1 |', '| --- | --- | --- | --- | --- |',
  ...Object.entries(intents?.metadata?.per_class || {}).map(([label,r]) => `| ${label} | ${r.support} | ${r.precision} | ${r.recall} | ${r.f1} |`), '',
  '## 非零混淆项', '',
  '| 标注类别 | 预测类别 | 数量 |', '| --- | --- | --- |',
  ...confusion.map(r => `| ${r.expected} | ${r.predicted} | ${r.n} |`), '',
  '## 回复评分列表', '',
  '| 场景 | 轮次 | 实际 Agent | 实际意图 | 综合分 | 通过 | Judge 失败 |', '| --- | --- | --- | --- | --- | --- | --- |',
  ...replies.map(r => `| ${cell(r.metadata.case_id)} | ${(r.metadata.turn || 0)+1} | ${cell(r.metadata.agent_type)} | ${cell(r.metadata.intent)} | ${cell(r.scores.overall)} | ${r.passed?'是':'否'} | ${r.metadata.judge_failed?'是':'否'} |`), '',
  '## 使用限制', '',
  '固定合成回归集，非真实用户抽样。每类只有 6 条，不足以证明类别性能稳定。新旧数据集不同，不能将本次指标与旧冒烟集直接比较为提升或退化。',
  '逐批原始报告、完整请求、模型健康信息与运行元数据位于同一目录；逐条样本及真实回复见 samples-and-replies.md。', ''
]
const samples = ['# 全部评测样本与真实回复', '', `运行编号：${report.run_id}。内容来自本轮 API 返回，未改写模型回复。`, '',
  '## 意图逐条结果', '', '| ID | 输入 | 标注 | 预测 | 命中 | LLM 失败标记 |', '| --- | --- | --- | --- | --- | --- |',
  ...(intents?.metadata.cases || []).map(r => `| ${cell(r.case_id)} | ${cell(r.message)} | ${r.expected} | ${r.predicted} | ${r.expected===r.predicted?'是':'否'} | ${r.reasoning==='LLM 失败'?'是':'否'} |`), '', '## 对话实际回复', '']
for (const r of replies) {
  samples.push(`### ${r.metadata.case_id} · 第 ${(r.metadata.turn || 0)+1} 轮`, '', `问题：${r.metadata.question}`, '',
    `Agent：${r.metadata.agent_type}；意图：${r.metadata.intent}；Judge 综合分：${r.scores.overall ?? '无有效评分'}。`, '',
    '人工核验要点：' + (r.metadata.review_criteria || []).join('；') + '。', '', '实际回复：', '',
    ...r.metadata.response.split('\n').map(line => '> ' + line), '')
  if (r.metadata.judge_failed) samples.push(`Judge 错误：${r.metadata.judge_error}`, '')
}
await writeFile(join(dirname(path),'statistics.md'), lines.join('\n'),'utf8')
await writeFile(join(dirname(path),'samples-and-replies.md'), samples.join('\n'),'utf8')
console.log('已生成 statistics.md 和 samples-and-replies.md。')
