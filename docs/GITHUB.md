# Neurol 源码与版本管理

项目仓库为 [lidashuai1234/neurol](https://github.com/lidashuai1234/neurol)。

## 获取代码

在准备存放项目的目录打开终端，执行以下命令。已有同名项目时，请先选择另一个存放目录。

~~~powershell
git clone https://github.com/lidashuai1234/neurol.git
Set-Location neurol
git remote -v
~~~

请按 [本地运行](../README.md#本地运行) 配置服务。将模型密钥与 Redis 密码写在本地的 .env 文件中。仓库中的 .env.example 只用于提供配置示例。

## 提交更改

在自己的克隆目录中查看改动。以下命令以更新 README.md 为例，按实际修改的文件选择提交范围。

~~~powershell
git status --short
git add -- README.md
git diff --cached
~~~

检查暂存内容，确保没有密钥、咨询记录、数据库、评测原始输出或个人文件。确认后执行以下命令。

~~~powershell
git commit -m "Update Neurol documentation"
git push
~~~

## 版本和部署

docs/source-manifest.json 记录v3 源码包中各文件的 SHA-256 摘要，清单自身不参与计算。Git 检出时可能转换文本行尾，校验发布包时请使用原始 ZIP 解压后的字节。

代码推送和站点部署分开进行。新部署请查看 [服务器部署](DEPLOY.md)。使用既有部署脚本的站点请查看 [升级与回滚](DOMAIN-eeecho.cn.md)。
