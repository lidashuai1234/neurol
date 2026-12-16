# Neurol 与客服兼容模式的 Skills

服务通过 `SkillManager` 读取 Markdown、文本或 JSON。Neurol 医疗模式默认读取 `skills/medical`，客服兼容模式加载客服、技术、账单规则。可用 `ECHOMIND_SKILLS_DIR` 指定目录。

| 默认医疗 Skill | 主要职责 |
| --- | --- |
| [医疗健康咨询规范](medical/health_safety/SKILL.md) | 急症优先、健康咨询边界和脱敏 |
| [预检分诊与报告说明](medical/triage/SKILL.md) | 科室建议、报告整理和复诊准备 |
| [用药信息查询规范](medical/medication/SKILL.md) | 说明书匹配、资料适用范围及转介 |
| [挂号预约服务规范](medical/appointment/SKILL.md) | 预约、改期取消、签到及到院材料 |

原客服 Skill 目录：

```text
skills/general_customer_service/SKILL.md  # 通用客服：接待、澄清、分流、投诉和转人工
skills/technical_support/SKILL.md         # 技术支持：故障排查、接口错误、部署配置和安全边界
skills/billing_support/SKILL.md           # 账单服务：扣款、退款、发票、订阅和财务审核
```

## Skill 文件格式

推荐每个 Skill 使用独立目录，并将主文件命名为 `SKILL.md`：

```text
skills/<skill_name>/SKILL.md
```

文件顶部使用简单 front matter：

```markdown
---
name: 技术支持处理规范
description: 适用于 TechnicalAgent 的故障排查和升级处理规范
keywords: 报错,错误,接口,API,部署,超时,500,401,日志
agents: technical
enabled: true
---
```

字段说明：

- `name`：Skill 展示名称，会出现在注入给模型的 prompt 中。
- `description`：简短说明，方便 `/skills` 接口排查。
- `keywords` 可选，用英文逗号分隔。留空时只检查角色与启用状态。
- `keyword_mode` 默认是 `required`，配置关键词后需要命中才注入。医疗 Skill 使用 `prefer`，指定角色后优先加载关键词命中的规则，其余同角色规则也会按预算注入。没重复药名的追问仍能加载岗位要求。关键词不承担急症判断。
- `agents`：适用角色，多个值用逗号分隔。客服角色有 `general`、`technical`、`billing`。医疗规则可绑定 `triage`、`medication`、`appointment`、`escalation` 和分类角色 `medical_intent`。
- `enabled`：是否启用，支持 `true/false`。

## 编写要求

- 延续客服的角色定位、回复总原则、必要信息、处理流程、常见场景、输出样式、升级条件、禁止事项及示例。共享规则集中在总规范，各岗位描述自己的职责。
- 原客服的 Agent 在生成回答时可注入完整匹配规则，受单份正文和总字符预算限制。医疗模式的语义分类只从四份规范提取 `## 意图分类规则`。明确规则命中的请求直接分类。
- 配置模型后，医疗 Agent 注入共同规范和岗位 Skill，直接回答当前问题。使用已核对资料时附来源。未收录的单一药品可以使用模型做一般科普，标明未核对。匹配到的说明书栏目和报告字段由程序输出。急症条件及资料选择逻辑在代码中维护。
- 维护示例时使用合成输入。遇到个人用药、病历细节和预约身份资料，应引导用户到医生、药师或医院的正式渠道核对。

## 热加载

服务能读到更新后的文件时，可以在「医疗资料 → 医疗咨询 Skills」点击「重新加载」。本机发布版也可以直接调用以下接口：

```powershell
curl.exe -X POST http://127.0.0.1:8088/api/python/skills/reload
```

用 `GET /skills` 查看加载数量、适用角色、字符数和错误信息。挂载源码的开发容器可直接重载。镜像部署请先把更新的 Skill 随后端镜像发布。

原架构的实际接入情况见[能力复用核对表](../../docs/CAPABILITIES.md)。
