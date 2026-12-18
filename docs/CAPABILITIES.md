# Neurol 与原客服架构的能力复用

普通咨询沿用客服的编排、模型、检索、监控和记忆组件。医疗分支增加急症优先、岗位分工、资料核对和会话隔离。设置 `NEUROL_MODE=customer_service` 可运行旧客服后端，旧客服角色和模板不会参与医疗咨询。

## 用一次请求核对流程

```mermaid
flowchart TD
  A["网页 POST /chat"] --> B{"明确急症信号？"}
  B -- 是 --> C["CRITICAL → EscalationAgent → 即时提醒"]
  B -- 否 --> D["MemoryManager 读取同一访客和会话"]
  D --> E["IntentRecognizer 融合模型、关键词、向量，识别主意图与附加意图"]
  E -- 急症 --> C
  E -- 常规咨询 --> F["AgentOrchestrator 打分、选择主角色和协作角色"]
  F --> Q["通用健康咨询、问候或澄清"]
  Q -- 有匹配主题 --> H
  Q -- 无资料 --> R["按需澄清或标识未核对的常识，超出范围时说明边界"]
  F --> G["按当前诉求并行派发分诊、用药、挂号任务"]
  G --> H["MCPToolManager 改写、并行检索 ChromaDB、去重、重排"]
  H --> I["核对资料，缺项按编号补查，注入岗位 Skill"]
  I --> J["共用模型工具循环，校验工具白名单和回答内容"]
  J -- 多任务 --> K["ResponseComposer 合并回答、语义去重、核对冲突"]
  K --> M{"汇总完整且满足医疗约束？"}
  M -- 是 --> N["采用模型合并结果"]
  M -- 否或模型不可用 --> O["规则合并、去重，提示核验可识别的冲突"]
  N --> P["附加受保护原文、合并引用"]
  O --> P
  P --> L["记录调用、写入记忆、返回前端"]
  J -- 单任务 --> L
```

| 模块 | 医疗模式中的实际调用 | 使用条件与差异 |
| --- | --- | --- |
| AgentOrchestrator | 领域评分、角色选择、异步并行、降级、回复汇总和追踪。报告和症状同属分诊岗位，可拆成两个任务。 | 两个场景调用同一个 ResponseComposer。模型整合候选正文、消除同义重复、处理冲突。医疗场景校验后附上受保护内容。急症直达，单一问题按需选一位角色。 |
| IntentRecognizer | 普通咨询融合 LLM、规则和本地文本向量。多意图保留独立任务。 | 保留 `learn()` 进程内更新模板的能力，需要可信纠错输入。不会自动用访客病情训练。 |
| MCPToolManager | 共享检索工具、查询改写、并行召回、去重、按需重排、熔断、300 秒子查询缓存。导入后清缓存。 | 改写和重排各限时 4 秒，超时使用原问题或原顺序。精确核验可用资料编号。模型能通过原工具循环复核本轮允许的资料。 |
| KnowledgeBase | 27 篇内置资料启动时幂等导入独立的 ChromaDB 集合。可导入院务文档。 | 临床信息按已核对的原文筛选。标注出处的导入文档仅用于匹配机构的挂号和报告流程。未收录单药的一般科普单独标记。 |
| MemoryManager | Redis 保存近轮消息和摘要，ChromaDB 保存情景主题和明确表达的沟通偏好。 | 医疗主题按访客和会话过滤，偏好可在同访客使用。故障时回到前端最近六条历史。急症不等待数据库，不保存原文，短追问可以使用本进程最近的急症标记。 |
| PerformanceMonitor | 在线采集指标、告警、同类型实例扣分。 | 默认一类一实例，增加同类型实例后才有实际选择余地。 |
| Evaluator | 复用意图指标、对话质量和 LLM-as-Judge。默认 52 条意图、21 组对话、29 轮回复。 | 在评测时运行，使用独立评测上下文。Judge 失败不计为有效分数。 |
| Skills | 四个岗位和一份共用规范。关键词决定优先级，分类读取分类章节，回答读取岗位指引，汇总只读取合并规则。 | `POST /skills/reload` 重新加载。急症走程序固定提醒。 |

## 与原客服逐步比对

以发布目录中提交 `1d662fe` 的 EchoMind 为对照。下表列出共同入口和医疗场景实际替换的部分。原客服代码仍在发布目录，可切换后端模式验证。

| 检查位置 | 共用的执行路径 | 医疗扩展 |
| --- | --- | --- |
| [聊天入口](../backend/api/main.py) | `chat → get_context → recognize_intent → run → 写回记忆` | `_chat_turn` 统一执行，先检查明确急症，识别当前访客。普通医疗问答用 `save_turn` 成对写入并提取偏好，旧客服分别写两条并异步更新画像。 |
| [意图分类](../backend/core/intent_recognizer.py) | `recognize → _pattern_recognize + _llm_recognize + _embedding_recognize → _vote` | 独立意图、医疗模板、追加诉求、危险信号优先。向量分支默认是本地字符 n-gram，知识库检索才使用 ChromaDB 向量。 |
| [编排与工具](../backend/agents/agent_orchestrator.py) | `run → _route_decision → _domain_scores / _collaboration_targets → run_parallel → asyncio.gather → _execute → _best_agent` | `_medical_labels` 保留多种意图，`role_question` 按职责拆分。医疗岗位先查资料再生成，客服按模型请求调用工具。两者使用 `BaseAgent._run_tool_loop` 做白名单校验、执行和回传。 |
| [最终回答](../backend/agents/agent_orchestrator.py) | `run_parallel → ResponseComposer.compose → 模型合并候选正文` | [医疗汇总校验](../backend/agents/medical_composition.py) 预先发现明确的院务冲突，保留不同情形的条件。生成后校验关键标志、数字及科室，最后附加原报告字段、精确说明书、用药核对事项和一次声明。 |
| [失败路径](../backend/agents/medical_composition.py) | 任一角色失败时保留其他已成功的回答，汇总模型失败时有程序合并。 | 医疗角色失败使用对应领域资料。旧客服回退到通用客服。规则回退能识别部分重复句和明确的证件、医保、预约及签到要求冲突，无法覆盖任意语义矛盾。 |

可执行的双场景比对见 [test_both_modes_reach_shared_tool_loop_and_final_composer](../backend/tests/test_medical_scene.py)。测试分别输入客服「登录故障＋重复扣款」和医疗「发热分诊＋挂号」。替换远端模型为可计数的响应，断言双方角色各执行一次同一个工具循环，然后再执行一次最终生成，并确认用户实际收到合并正文。

## 如何确认用到了模型

查看消息下方的“查看调用”。多任务关注“最终汇总”，`composition.mode=model` 表示实际采用模型写出的合并正文，`fallback` 表示使用规则合并。字段 `reason` 说明触发原因，`duplicates`、`conflicts` 只统计程序识别的重复和冲突，不包含模型内部判断。单任务无须汇总。`agent_replies` 记录各岗位、意图、实际回复方式及采用的模型。`model` 表示模型正文已采用，`reference_fallback` 表示改用资料，`mixed` 表示各岗位的回复方式不同。工具的 `query_count`、`candidates`、`cached`、`reranked` 可用于分析检索。一次检索可能命中缓存中的部分子查询。模型回复启用和某轮实际生成是两项独立检查。

## 删除和数据范围

侧栏删除会向 `DELETE /conversations/{conv_id}` 发送当前访客凭据。服务端删除该会话的 Redis 消息和摘要、ChromaDB 情景及偏好记录，并清理进程内对应调用记录。前端收到确认后才清除标签页中的会话。刷新同一标签页会保留列表。关闭标签页会丢失列表和访问凭据，不能代替主动删除。数据已导出的文件、第三方模型服务记录、运维备份不在会话删除范围内。

本版本面向单个后端进程的演示部署。真实模型服务会接收经过有限字段遮盖的咨询内容和上下文。请用合成示例，勿提交身份信息和原始病历。多进程部署需要将锁及调用追踪移到共享存储。

## 源码入口

- [API 模式配置、工具注册、会话上下文和评测](../backend/api/main.py)
- [意图识别与在线模板方法](../backend/core/intent_recognizer.py)
- [Agent 执行、并行处理和路由评分](../backend/agents/agent_orchestrator.py)
- [知识库与医疗资料校验](../backend/mcp/knowledge_base.py) · [工具调度](../backend/mcp/tool_manager.py)
- [监控](../backend/monitor/performance_monitor.py) · [评测](../backend/evaluation/evaluator.py) · [Skill 编写与热加载](../backend/skills/README.md)
