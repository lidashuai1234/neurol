# Neurol 健康咨询助手

[在线体验](https://eeecho.cn/) · [项目源码](https://github.com/lidashuai1234/neurol) · [本地运行](#本地运行) · [评测方法](docs/EVALUATION.md)

Neurol 是一款基于多 Agent 协作的健康咨询助手，提供健康科普、预检分诊、用药科普、挂号引导和检查报告查询指引。后端使用 Python 和 FastAPI，前端使用 Vue 3 和 Nginx，Redis 与 ChromaDB 分别支持会话记忆和向量检索，通过 Docker Compose 部署。

当用户问“头痛应该挂什么科，初诊要带哪些材料？”时，系统可以同时调用分诊与挂号 Agent，分别检索资料，再合并回答、去除重复内容并检查冲突。用户可以在页面查看调用过程和资料来源。体验时请使用虚构示例，避免提交姓名、证件号或真实病历。

## 意图与分工

| 意图 | 处理角色 | 给用户的结果 |
| --- | --- | --- |
| `health_education` | GeneralHealthAgent | 低风险健康科普、习惯记录和就医沟通准备 |
| `greeting` / `other` | GeneralHealthAgent | 接待、澄清、说明服务范围 |
| `symptom_query` | TriageAgent | 可咨询的科室与就诊准备 |
| `report_query` | TriageAgent | 查询路径、参考区间说明及已提供字段的整理 |
| `medication_query` | MedicationAgent | 药品科普、匹配剂型及规格的公开说明书，以及个人用药转介 |
| `appointment` | AppointmentAgent | 官方渠道、院区、签到及材料 |
| `emergency` | EscalationAgent | 确定性急救提醒，急症优先级为 `CRITICAL` |

本助手提供健康信息及就医引导，不替代医生诊断或处方。需要挂号或查询个人报告时，从医院官方渠道办理。

## 本地运行

在文件资源管理器进入本目录，通过地址栏打开 PowerShell。先启动 Docker Desktop。首次配置时执行下列命令，在记事本填写 Redis 密码。填写可用的模型配置后，常规咨询可生成资料引导，语义分类和 Judge 也可调用模型。无模型密钥时仍可使用内置资料、规则分类和急症提醒。

```powershell
Copy-Item .env.example .env
notepad .env
```

保存后启动。

```powershell
docker compose up -d --build
docker compose ps
```

打开 [Neurol](http://127.0.0.1:8088)。初始化完成后，健康接口返回 `name: Neurol 健康咨询助手` 与 `mode: medical`。Compose 的服务标识 `echomind` 和项目名沿用部署已有的标识，方便继续使用持久卷与代理配置。

## 实现位置

- `backend/core/medical.py` 包含急症规则、典型医疗表达与追问识别。`backend/core/intent_recognizer.py` 新增六类医疗意图，普通问题融合模型、关键词和本地文本向量，保留复合诉求。
- `backend/agents/agent_orchestrator.py` 注册通用健康、分诊、用药、挂号四个咨询岗位和医疗打分规则。多个岗位并行检索，复用原模型工具循环，多角色回答经原 `ResponseComposer` 合并、去重、核对冲突，调用追踪同时显示角色结果与最终汇总方式。同角色多实例沿用成功率、延迟及监控扣分选实例。急症直接走 EscalationAgent，详情见官方急救指引。[国家卫健委急救指引](https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202607/t20260713_4759730.html)
- `backend/skills/medical` 包含四份岗位 Skill 和一份共同规范。语义分类按需读取「意图分类规则」章节。常规回复把对应岗位与共同规范注入模型，程序附上已核对的参考资料和来源。
- 分类、回答和汇总仅注入对应章节。关键词用于优先排序，不要求追问重复原词。热加载先核对岗位、章节和长度，校验失败保留旧规则。可在查看调用中检查岗位的 `fallback_reason`。
- `backend/agents/medical_reply.py` 结合提问和资料生成回答。`reply_mode=model` 表示采用了有资料支持的模型回复。未收录的单药科普可由模型回答，标为 `model_general`，无本地核对来源。名称不明或校验失败时请求用户核对。具体产品的说明书栏目和已提供的报告字段由程序输出。
- `backend/mcp/medical_reference.json` 包含 27 篇公开资料，覆盖六种常见药的通用名科普。启动时幂等导入独立的 `neurol_medical_v1` 集合。医疗资料页支持向量检索和导入公开文件。
- `frontend/src/App.vue` 提供咨询入口、引用链接和急症提示。同标签页刷新保留会话。Redis 和 ChromaDB 提供记忆，前端最近六条消息用于降级。咨询侧栏提供删除和确认操作。模型配置填写在服务端 `.env`。

参阅公开资料原文。[检验报告](https://wjw.beijing.gov.cn/bmfw_20143/jkzs/jksh/202408/t20240801_3764136.html) · [医院挂号](https://www.jiyang.gov.cn/gongkai/site_jiyangquqwsjkjrjnsjyqrmyyb/channel_jn_jiyangquqwsjkjrjnsjyqrmyyb_43d/doc_64bd2d06ed82555ef77b17df.html) · [两份药品说明书范本](https://www.nmpa.gov.cn/directory/web/nmpa/images/1672728602691034318.pdf#page=34)

## 开发与验收

```powershell
cd frontend
npm ci
npm test
npm run dev
```

Vite 默认通过根目录 Compose 的 8088 代理，开发页面监听 5173。如果 FastAPI 单独运行，先设置 `$env:VITE_PYTHON_API_URL = 'http://127.0.0.1:8000'` 再启动 Vite。

- [本地验收与已部署站点更新](docs/LOCAL.md)
- [在阿里云上更新 eeecho.cn 并验证模型](docs/DOMAIN-eeecho.cn.md)
- [原客服架构与 Neurol 的能力复用核对表](docs/CAPABILITIES.md)
- [医疗评测与旧客服回归集](docs/EVALUATION.md)
- [验证记录](docs/VERIFICATION.md)
- [获取源码与更新代码](docs/GITHUB.md)
- [服务器部署及 HTTPS](docs/DEPLOY.md) · [实验室服务器部署](docs/LAB-DEPLOY.md)
