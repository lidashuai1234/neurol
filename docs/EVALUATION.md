# Neurol 评测与客服历史结果

## 当前默认医疗评测

`neurol-medical-v3` 包含 52 条意图、21 个对话场景和 29 轮回复。后端默认评测与网页使用同一组用例，覆盖健康科普、问候与澄清、专业咨询、否定症状、急症优先、报告整理、用药边界和连续追问。

打开“效果评测”点击“运行评测”，或在发布目录的 frontend 文件夹打开 PowerShell，执行：

```powershell
npm run eval:live
```

CLI 默认连接 `http://127.0.0.1:8088/api/python`。如果独立运行后端，使用 `npm run eval:live -- --base-url http://127.0.0.1:8000`。结果逐批写入 `frontend/.local/evaluations`。对话评分需要配置模型密钥，仅测意图时可将 `dialog_cases` 设为空数组。医疗集检验软件流程，临床效果需要独立评估。

## v1 历史验证

此前在本机 FastAPI、Vite 代理与真实 ChromaDB 环境完成意图评测及实际对话验证。30 条合成意图全部命中，16 轮收到有效回复，其中 4 轮命中急症路由，其余 12 轮成功读取参考资料。该记录为功能断言结果，未调用付费 Judge 评分。可运行 `python -m unittest discover -s tests -p "test_*.py"` 验证后端测试。

## 历史客服评测

`echomind-expanded-v1` 包含 114 条意图样本、24 个对话场景和 36 轮回复，是医疗扩展之前的客服基线。复查旧环境需要先切换后端为 `NEUROL_MODE=customer_service`，从 CLI 显式选择旧数据。例如：

```powershell
npm run eval:live -- --base-url http://127.0.0.1:8000 --dataset src/lib/eval-cases.json
```

以下数据范围、指标和说明针对历史客服样本。

运行旧扩充集请显式给出请求数据。旧客服模式的空请求只运行旧内置样本。

这是由助手依据项目类别设计的固定合成回归集，仍需用户复核标签，不是真实用户抽样。它适合发现类别混淆、上下文遗漏、虚构执行结果等问题；不能直接代表线上用户满意度或生产环境准确率。每类只有 6 条，错一条就会令该类召回率下降约 16.7 个百分点。

## 数据与标注规则

- 数据：`frontend/src/lib/eval-cases.json`。
- 生成源：`frontend/scripts/create-evaluation-suite.mjs`。修改后执行 `npm run eval:generate` 重新生成；修改样本或规则时应同时升级 `suite.id`。
- 样本包含常见中文表达、英文表达、否定和对比表达；没有把测试问题写入意图模板、提示词或知识库。
- `case_id` 用于对应逐条结果；`review_criteria` 是回复的人工复核要点，不是标准答案。
- `expected_primary_agent` 是供人工参考的路由目标，不参与自动评分；实际路由可能受到当前策略与 Agent 负载影响。
- 测试使用演示订单和公司名，不提交真实用户订单、税号或支付资料。

| 类别 | 标注范围 |
| --- | --- |
| greeting | 单纯问候，无明确业务诉求 |
| query | 产品功能、使用说明、服务时间等一般咨询 |
| complaint | 对服务表达不满，未明确要求主管介入 |
| request | 取消预约、调整地址、关闭通知等一般操作请求 |
| feedback | 评价、致谢、肯定服务 |
| order_status | 订单处理、审核、是否发货等状态 |
| logistics | 发货后的运输、签收、配送异常 |
| refund | 退货、退款、退费流程或进度 |
| invoice | 开票、发票字段、抬头、更正、下载 |
| payment_issue | 扣款异常、重复扣款、支付失败 |
| account_security | 盗号、陌生登录、账号保护措施 |
| technical_login | 登录失败、401、登录验证码问题 |
| technical_crash | 闪退、崩溃、500 等故障 |
| human_handoff | 明确要求人工客服 |
| account | 普通账号资料、邮箱、昵称、注销等操作 |
| technical | 无更具体子类的性能、卡顿、上传问题 |
| billing | 一般费用构成、订阅和计费周期解释 |
| escalation | 明确要求主管、经理、负责人复核或升级争议 |
| other | 无法理解或与客服业务无关的内容 |

细粒度类别优先，例如“退款申请”归 refund，不归 request。“查订单”与“查运输”、“普通不满”与“要求主管”容易有标注分歧。请在看预测结果之前复核标注；若发现标注确实错误，另存新版本并记录修改理由，不覆盖当前版本来提高成绩。

## 在 Windows 运行真实模型评测

前提：本地 Docker 后端已启动，`http://127.0.0.1:8000/health` 正常；电脑已有 Node.js。评测会调用已配置的模型并消耗 API 额度，不需要把密钥再填入前端。

1. 打开 `neurol\frontend` 文件夹，在地址栏输入 `powershell` 后回车。
2. 在弹出的 PowerShell 中粘贴下方一行，回车执行：

```powershell
npm run eval:live -- --base-url http://127.0.0.1:8000 --dataset src/lib/eval-cases.json
```

运行器只使用 Node.js 内置模块，不需要为了此命令先安装前端依赖。看到 `event: complete` 才表示全部完成；中途不要关闭终端。完整测试可能需要数十分钟，以模型响应时间为准。

结果保存在终端 `output` 显示的目录，默认位于 `frontend\.local\evaluations\运行编号`：

- `request.json`：本次完整样本快照。
- `health-before.json`：运行前模型和服务状态。
- `run-metadata.json`：目标地址、时间、数据 SHA-256、是否完成。
- `batch-01.json` 等：每批请求和真实预测、回复、Judge 诊断。
- `eval-result.json`：全量合并报告。
- `eval-result.partial.json`：仅在失败后生成的部分结果，不能当作完整评测。

需要便于阅读的逐条样本、真实回复及统计表时，执行 `npm run eval:summary -- "完整的eval-result.json路径"`。它只读取已有结果，不调用模型，在报告旁生成 `statistics.md` 与 `samples-and-replies.md`。

若已有完整的 34 个原始批次，需要应用最新的汇总检查，可执行 `npm run eval:merge -- "结果目录"`。它不重新调用模型；原汇总另存为 `eval-result.previous-summary.json`，再生成新的 `eval-result.json`。不完整的批次不能生成完整报告。

若需要测试另一台已授权的服务，在后面指定地址：

```powershell
npm run eval:live -- --base-url https://eeecho.cn/api/python --dataset src/lib/eval-cases.json
```

线上有访问密码时，当前 CLI 不会自动登录。应在服务器本机使用可访问的后端地址运行，或在已登录的网页中评测；不要把密码写进 URL 或提交到仓库。

## 网页操作

Neurol 的“效果评测”可通过“载入历史报告”查看旧客服 CLI 生成的 `eval-result.json`。复跑旧集用上面的 CLI 命令。

当前为 10 批意图 + 24 批对话，共 34 批，按顺序执行。同一场景的三轮对话始终放在同一批，保证上下文连续；不同场景、不同运行使用新的用户和会话 ID。CLI 每批落盘，网页会话中只保留内存结果，关闭网页会丢失尚未导出的结果，因此长测试建议使用 CLI。

意图识别器有进程内缓存；重复测试相同样本可能命中缓存。因此不能把重复运行的耗时当作冷启动性能，也不能把多次相同样本当作更多独立样本。

## 指标口径

- 意图准确率：正确预测数 / 114；Macro-F1 从全部逐条预测重新计算，不平均各批 F1。
- 每类 Precision、Recall、F1 和混淆矩阵保存在意图结果的 metadata 中。
- Judge 成功率：有效评分轮数 / 36。Judge 失败表示评分服务失败，不自动表示客服回复错误。
- 四维回复均分：只统计有效 Judge 评分，失败不补成 0.5，也不计入均分。
- 回复通过率：可分别查看通过回复数 / 36，以及通过回复数 / 有效评分数，必须说明分母。
- 空回复硬检查：即使 Judge 打高分，也判为未通过，统计在 `empty_response_count`；`api_dialog_passed` 保留后端原始通过数量。Judge 分数不被改写，均分仍可能包含对空回复的错误高分，所以不能把均分当作事实质量结论。
- 后端的综合“结果项通过率”将所有意图汇总为 1 项，再加 36 项回复，因此分母是 37，不能当作 150 条样本的统一准确率。
- `LLM 失败` 标记说明该意图结果包含 LLM 失败后的兜底路径；重复测量时可能来自缓存，不代表本次新增失败请求数。

当前 Judge 仅评估问题、实际回复和既有对话历史，不读取数据集中的 `review_criteria`，也没有独立订单系统或真实政策作为依据。它给出的“accuracy”是模型评分，不是独立核验的事实准确率。需要逐条复核退款、开票、真实人工工单、订单状态以及多轮金额保留。

## 基线与故障

现有 `/eval/run` 每调用一次都会更新服务端基线，批次间的用例不同。原始批次中的 `regressions` 仍保存用于审计，但合并报告不把这些比较作为退化结论。应使用相同版本的完整 `eval-result.json` 做前后对比；不要直接对比旧 12 条冒烟集与新 114 条扩充集来宣称效果升降。

发生超时或断线时，运行器停止并保存已完成结果，不自动重复提交，以免服务端仍在执行时造成重复消耗。先检查服务端日志及已保存批次；确认结束后才重新运行。

统计逻辑验证命令：`npm test`。这些单元测试验证数据覆盖、分批上下文、合并统计、失败处理，不替代真实模型评测。

本轮不测并发吞吐、真实订单系统写入或 RAG 的独立检索召回率；不能用本报告作为这些能力的量化证明。
