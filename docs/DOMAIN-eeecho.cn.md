# 在阿里云更新 eeecho.cn 为 Neurol

已有 Neurol 且模型已启用时，将 `Neurol-Health-v3.tar.gz` 上传到 ECS 的 `/root/`，然后直接执行第 3 节。无需重新配置域名和密钥。升级会短暂重启前后端，请在无人使用时操作。

原部署在 `/root/eeecho-deploy/EchoMind-Web-Release`，Compose 项目名为 `eeecho`。从该目录替换应用前后端。原站点的访问地址为 [https://eeecho.cn](https://eeecho.cn/)，已有 DNS、Caddy、证书和访问口令可沿用。DeepSeek 在云端运行，由 ECS 后端通过 API 调用，ECS 无需 GPU。

## 1. 上传发布包

在阿里云 ECS 点击远程连接并通过 Workbench 的终端连接登录。打开文件管理，在 `/root/` 上传 `Neurol-Health-v3.tar.gz`。以下命令均在该 Workbench Linux 终端执行。[阿里云 Workbench 文件上传](https://help.aliyun.com/zh/ecs/user-guide/manage-files)

```bash
cd /root/eeecho-deploy/EchoMind-Web-Release
docker compose ls
ls -lh /root/Neurol-Health-v3.tar.gz
```

确认 `eeecho` 正在运行，且它的 Compose 文件路径与当前目录一致。若路径改变，请进入实际目录。若项目名已更改，需先调整脚本中固定的项目名 `eeecho`。

## 2. 备份并启用模型

```bash
install -d -m 700 /root/neurol-backups
backup_file="/root/neurol-backups/before-neurol-$(date +%Y%m%d-%H%M%S).tar.gz"
tar -czf "$backup_file" .env backend frontend && printf '%s\n' "$backup_file"
```

记录输出的备份路径。打开原来的配置文件。

```bash
vi .env
```

修改或补齐下面几项。保留已有的 Redis 密码及域名、访问口令配置。已经有能用的 DeepSeek 密钥和模型配置时，直接沿用。示例使用 DeepSeek 的 Anthropic 兼容入口和项目原有的 `deepseek-v4-pro`。[DeepSeek Anthropic 兼容 API](https://api-docs.deepseek.com/zh-cn/guides/anthropic_api/)

```dotenv
NEUROL_MODE=medical
NEUROL_GENERATE_REPLIES=true
ANTHROPIC_API_KEY=填你的真实 DeepSeek API 密钥
ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
ANTHROPIC_MODEL=deepseek-v4-pro
```

`vi` 中按 `i` 编辑，按 `Esc` 后输入 `:wq` 回车保存。模板的密钥占位文字要换成真实密钥。只在服务器填写，勿截图或提交到 GitHub。若你曾自定义 `ECHOMIND_SKILLS_DIR`，确保它指向本次发布的医疗规则 `/app/skills/medical` 或移除自定义行。旧部署默认的 `/app/skills` 会自动选取医疗子目录。

如果原站已取消访问口令，匿名访客可以调用付费聊天和评测接口。仅作面试演示时可沿用或恢复演示口令。

## 3. 更新前后端

本次发布适用于已有 Neurol 镜像的站点。核对上传包的 SHA-256 与本次随包说明一致后执行。启动时会补充内置资料，备份和回滚仅覆盖代码、前端与挂载配置。请保留原有网关，勿使用 `--remove-orphans`。

在阿里云 Workbench 的 Linux 终端完整复制以下命令。脚本要求当前项目的 Redis、ChromaDB、后端及前端都在运行，且本机有对应镜像。

```bash
cd /root/eeecho-deploy/EchoMind-Web-Release &&
echo 'e63151e3f8110a8613d896ae7d9a5e5e947fcbca5ed260d862a0518dc40c3f2b  /root/Neurol-Health-v3.tar.gz' | sha256sum -c - &&
tar -xzf /root/Neurol-Health-v3.tar.gz deploy/update-neurol.sh &&
bash deploy/update-neurol.sh
```

脚本在独立目录解包，将旧的 backend、frontend 与原挂载配置保存在 `/root/neurol-backups/pre-multi.*`。保留原 `.env`、基础 Compose 文件、数据库卷和网关。升级不会重新构建镜像，也不需要在服务器上运行 npm。脚本检查医疗模式、回复生成开关和前端入口，失败时尝试恢复旧目录并重启原应用。脚本最后一行打印对应的回滚命令，请保存。备份可能包含旧配置，请保留在服务器上。

如果上一版在前端刚启动时出现 `curl: (56) Recv failure: Connection reset by peer`，随后显示“旧文件已恢复”，先手动查看第 4 节健康接口。若能看到 `status=ok`，可以用上面的新版包重新升级。请勿拿失败那次的备份路径做手动回滚，自动恢复时文件已经移回项目目录。

新版脚本在升级和恢复时都轮询首页和健康接口，连接重置、端口未就绪和临时 HTTP 错误会重试约 90 秒。升级还会比较发布包首页并检查 `release=neurol-health-v3`、至少五份 Skill 及急症岗位，并分别核对 `general_health_0`、`triage_0`、`medication_0`、`appointment_0` 的 `available_tools` 是否同时具备 `lookup_medical_reference` 与 `search_knowledge_base`。单独看到 `reply_generation_enabled=true` 只说明已启用模型回复。最终以脚本打印“应用切换成功”为准。

此次只操作业务容器，原来的 Caddy 网关由另一份 Compose 配置定义。出现 `Found orphan containers ([eeecho-gateway-1])` 时请保留网关，勿执行 `--remove-orphans`。如持续失败，检查 `docker compose -p eeecho -f compose.yml ps` 与 `docker compose -p eeecho -f compose.yml logs --tail=80 frontend echomind`。[Compose 启动顺序](https://docs.docker.com/compose/how-tos/startup-order/) · [curl 重试说明](https://curl.se/docs/manpage.html#--retry)

后续重启业务服务要带上两个配置文件。省略挂载配置可能重新启用旧镜像中的代码。

```bash
docker compose -p eeecho -f compose.yml -f compose.neurol.yml ps
```

## 4. 验证一次真实模型回复

先按[三轮咨询与删除验收](LOCAL.md)核对，再检查本机入口。

```bash
curl -fsS http://127.0.0.1:8088/api/python/health
```

确认 `release` 为 `neurol-health-v3`、`skill_count` 默认是 5、`agents` 含 `general_health_0`。新会话试问“什么是睡眠卫生？”，查看调用中应显示健康科普和健康咨询。确认 `mode` 为 `medical`，`reply_generation_enabled` 为 `true`。要验证真实生成，可在 [eeecho.cn](https://eeecho.cn/) 中发送“奥司他韦是治疗什么的？”，再追问“那它有什么副作用？”。回答应显示 **模型生成**，点 **查看调用** 能看到模型名称和资料工具。试问“二甲双胍是什么药？”时，当前版本可使用模型一般科普，标为 **模型科普 · 未核对**，无本地资料链接。也可在服务器运行以下命令查看 `reply_mode`、`reply_model` 和来源。

```bash
curl -fsS http://127.0.0.1:8088/api/python/chat \
  -H 'Content-Type: application/json' \
  --data '{"message":"第一次线上挂号，到医院要带什么材料？"}'
```

随后新开一个会话，输入模拟急症“突然胸痛、呼吸困难，怎么办？”。预期 `emergency`、`CRITICAL` 及即时急症提醒。明确急症由规则直接处理。

| 现象 | 检查 |
| --- | --- |
| `reply_generation_enabled` 为 `false` | 检查 `.env` 密钥是否非空，开关是否为 `true`，后端是否重新创建。 |
| `reply_mode=reference_fallback` | 模型请求失败或输出未通过校验。先在「查看调用」核对回退原因，再看后端日志。HTTP `401` 核对密钥；`402` 核对 DeepSeek 余额；`429` 核对并发；`APIConnectionError` 核对 ECS 出网和 DNS。 |
| `8088` 返回 `502` | 后端正在启动或启动失败。查看 `echomind` 日志和 Compose 容器状态。 |
| 本机入口正常，域名超时或出现 `502` | 核对 Caddy 容器状态和日志，确认安全组 80、443 入站规则仍放行。 |
| 域名跳到备案拦截页 | 用阿里云备案控制台核对这台 ECS 的备案接入状态。 [阿里云接入备案说明](https://help.aliyun.com/zh/ecs/user-guide/how-to-connect-a-registered-domain-name-to-alibaba-cloud) |

```bash
docker compose -p eeecho -f compose.yml ps
docker compose -p eeecho -f compose.yml logs --tail=80 echomind frontend
docker logs --tail=60 eeecho-gateway-1
```

Caddy 使用 Docker DNS 连接前端容器。确认 `eeecho-frontend-1` 已恢复后再重试域名。浏览器若仍显示旧标题，请强制刷新。[DeepSeek 错误码](https://api-docs.deepseek.com/zh-cn/quick_start/error_codes/)

## 5. 需要恢复旧版时

升级脚本成功后若要撤销，先进入原项目目录，再粘贴当时输出的完整回滚命令。回滚同样会备份当前应用。脚本仅恢复应用代码和原挂载方式。若单独修改过 `.env`，请按第 2 节的备份核对。数据卷及已删除的咨询记录不随代码回滚。

```bash
cd /root/eeecho-deploy/EchoMind-Web-Release
ls -dt /root/neurol-backups/pre-multi.*
```

如果原站点已删除，另按 [全新部署步骤](DEPLOY.md) 建站。仅在域名尚未指向当前 ECS 时，才在西部数码 DNS 控制台把根域名 `@` 的 A 记录改为这台实例实际的公网 IPv4。
