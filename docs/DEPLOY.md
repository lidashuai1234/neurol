# Neurol 部署：云服务器、域名和 HTTPS

已有 eeecho.cn 部署时，使用 [原站点更新步骤](DOMAIN-eeecho.cn.md)。

## 1. 准备条件

- 一台能运行 Docker Engine 与 Compose 插件的 Linux 云服务器。轻量演示可先按 2 核 / 4 GB 内存规划，实际需求取决于知识量、并发与镜像构建开销。
- 一个可管理 DNS 的域名，例如 echo.example.com。
- 服务器可访问模型提供方、容器仓库、Python/Node 包仓库和 embedding 下载地址。
- 一个有可用额度的模型 API key。

本项目需要常驻 Python、Redis、ChromaDB，不能仅把 Vue 静态文件放到 GitHub Pages 就获得完整 AI 功能。云服务器上的数据库只通过内部 Docker 网络访问。

Docker 安装按目标发行版执行官方文档，不要把不同发行版命令混用：[Docker Engine 安装](https://docs.docker.com/engine/install/)。
登录服务器后验证：
```bash
docker version
docker compose version
```

以下命令在服务器的 SSH 终端执行，不是在 Windows 本机 PowerShell 执行。

## 2. 取代码与填写配置

```bash
git clone https://github.com/lidashuai1234/neurol.git
cd neurol
cp .env.example .env
nano .env
```

在 `.env` 填写模型三项配置和 Redis 密码，并设置 `NEUROL_GENERATE_REPLIES=true` 生成咨询引导。先启动内部服务。
```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
curl --fail http://127.0.0.1:8088/api/python/health
```

结果应为 status=ok。若失败，先 docker compose logs --tail 100 echomind 查看原因。这个时候 8088 仅绑定服务器本机，外部访问不到是预期行为。

## 3. 配置 DNS 和网络入口

在域名 DNS 控制台添加 A 记录：主机记录 echo，值为服务器公网 IPv4。若配置 AAAA，也必须指向可用 IPv6，否则可能影响访问或证书申请。

放行服务器安全组及系统防火墙的 TCP 80、443；SSH 端口按你已有管理方式保留。不要为本部署额外开放 6379、8000、8001 或 8088。

本步骤只说明技术配置；域名/服务器所在地区的上线要求按服务商实际要求办理。

## 4. 生成演示访问口令

整个工作台包含知识写入、评测与监控，公网入口使用统一口令保护。只有可信的演示访问者应获得这个口令。

在服务器执行：
```bash
docker run --rm -it caddy:2-alpine caddy hash-password
```

根据提示输入你自己设置的访问密码，命令会返回哈希。将完整哈希添加到 .env，并填写域名和用户名：
```dotenv
SITE_DOMAIN=echo.example.com
DEMO_USER=demo
DEMO_PASSWORD_HASH='$2a$14$这里替换为命令生成的完整哈希'
```

哈希外面的英文单引号保留，以免 $ 被当成变量。明文密码只用于浏览器登录，不要写进源码。SITE_DOMAIN 不要带 https:// 或路径。
[Caddy basic_auth 官方说明](https://caddyserver.com/docs/caddyfile/directives/basic_auth)

## 5. 启动 HTTPS 入口

```bash
docker compose -f compose.yml -f compose.public.yml config --quiet
docker compose -f compose.yml -f compose.public.yml up -d --build
docker compose -f compose.yml -f compose.public.yml logs --tail 100 gateway
```

域名解析与端口正确时，Caddy 会自动申请、续期 HTTPS 证书。[自动 HTTPS 说明](https://caddyserver.com/docs/automatic-https)

访问 https://echo.example.com，输入 demo 和上一步的访问密码。网页右上角应显示服务已连接。
匿名访问验证：
```bash
curl -I https://echo.example.com
```
预期 401。浏览器成功登录后，对话、知识、追踪和评测都应通过同域名的 /api/python/ 请求后端。

登录口令不是用户账户系统。所有获准进入的人都能访问整套管理功能；若需要向不可信公众开放，需要另行实现账号、权限、用户数据隔离和调用限额。

## 6. 保存与更新

Redis、ChromaDB、应用数据和证书使用命名卷。普通重建容器会保留这些卷；不要使用 docker compose down -v，它会删除卷数据。正式迁移前，按实际数据量与一致性要求制定数据库备份。

更新源码后：
```bash
git pull --ff-only
docker compose -f compose.yml -f compose.public.yml up -d --build
```

再次执行 LOCAL.md 的网页验收步骤。修改 skills 文件后需重建后端镜像，使文件进入容器；页面“重新加载”只重新读取容器里已有文件。

## 7. 常见故障

- 502：看 frontend / echomind 日志，确认后端健康。
- 证书申请失败：看 gateway 日志，核对 DNS、80/443 和防火墙。
- 页面正常但模型失败时，按 [模型验收](DOMAIN-eeecho.cn.md#4-验证一次真实模型回复) 检查模式、模型兼容地址、密钥、网络和额度。
- 评测超时：前端等待上限 15 分钟，Nginx 上限 16 分钟；服务端任务可能仍在运行。长评测应分批，避免重复提交。
- 镜像构建无法下载：检查服务器对对应依赖源的网络访问，不要把 .env 提交到仓库“排查”。
