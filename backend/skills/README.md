# Neurol 与客服兼容模式的 Skills

服务通过 `SkillManager` 读取 Markdown、文本或 JSON。Neurol 医疗模式默认读取 `skills/medical`，客服兼容模式加载客服、技术、账单规则。可用 `ECHOMIND_SKILLS_DIR` 指定目录。

| 默认医疗 Skill | 主要职责 |
| --- | --- |
| [医疗健康咨询规范](medical/health_safety/SKILL.md) | 急症优先、健康咨询边界和脱敏 |
| [通用健康咨询与澄清](medical/general_health/SKILL.md) | 问候、健康常识、就医沟通和澄清 |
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
- `agents`：适用角色，多个值用逗号分隔。客服角色有 `general`、`technical`、`billing`。医疗规则可绑定 `general_health`、`triage`、`medication`、`appointment`、`escalation` 、分类角色 `medical_intent` 和合并角色 `medical_composer`。
- `enabled`：是否启用，支持 `true/false`。

## 编写要求

- 先写适用范围、哪些信息会改变下一步、何时需要转交，再写证据和风险边界。用户已经给出的信息不重复询问。按实际问题决定篇幅和顺序，避免固定开头、固定追问、必填话术或完整菜单。
- 医疗模式分类只读 `## 意图分类规则`，岗位生成只读共同规范和该岗位的 `## 回答指引`，多岗位汇总只读 `## 多岗位回答合并`。输出原文、急症优先、权限控制和冲突校验由程序负责。
- 维护五份默认规则时保持角色绑定和 `keyword_mode: prefer`。启动及热更新会校验章节、角色与字符预算。热更新不通过时返回 422 并继续使用上次有效规则。医疗规则不改变旧客服的全文注入方式。
- 配置模型后，医疗 Agent 注入共同规范和岗位 Skill，直接回答当前问题。使用已核对资料时附来源。未收录的单一药品可以使用模型做一般科普，标明未核对。匹配到的说明书栏目和报告字段由程序输出。急症条件及资料选择逻辑在代码中维护。
- 维护示例时使用合成输入。遇到个人用药、病历细节和预约身份资料，应引导用户到医生、药师或医院的正式渠道核对。

## 热加载

服务能读到更新后的文件时，可以在「医疗资料 → 医疗咨询 Skills」点击「重新加载」。本机发布版也可以直接调用以下接口：

```powershell
curl.exe -X POST http://127.0.0.1:8088/api/python/skills/reload
```

用 `GET /skills` 查看加载数量、适用角色、字符数和错误信息。挂载源码的开发容器可直接重载。镜像部署请先把更新的 Skill 随后端镜像发布。

原架构的实际接入情况见[能力复用核对表](../../docs/CAPABILITIES.md)。
