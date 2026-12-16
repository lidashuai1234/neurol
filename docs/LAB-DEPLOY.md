# 在实验室 Linux 服务器运行 Neurol

以下步骤使用外部模型 API，无需 GPU。先确认有权限在服务器运行 Docker 和常驻服务，并确认本机到服务器的 SSH 连接可用。服务器需能访问 GitHub、依赖源和模型接口，默认回环端口 8088 应空闲。

## 首次部署

在已登录的服务器终端执行以下命令。

~~~bash
docker version
docker compose version
git clone https://github.com/lidashuai1234/neurol.git
cd neurol
umask 077
cp .env.example .env
nano .env
~~~

仅在首次部署时复制配置模板。设置独立的 Redis 密码以及模型密钥、地址与模型名，并设置 NEUROL_GENERATE_REPLIES=true。再次部署时保留已有的 .env。

~~~bash
docker compose -p neurol-lab config --quiet
docker compose -p neurol-lab up -d --build
docker compose -p neurol-lab ps
curl --fail http://127.0.0.1:8088/api/python/health
~~~

## 从个人电脑访问

在个人电脑另开一个终端，将 USER 和 LAB_HOST 换成实验室账号和主机地址。若 SSH 端口有调整，请按实验室提供的连接方式设置。

~~~powershell
ssh -N -L 127.0.0.1:18088:127.0.0.1:8088 USER@LAB_HOST
~~~

保持窗口打开，访问 [Neurol 本地转发入口](http://127.0.0.1:18088/)。关闭 SSH 连接仅停止转发。需要暂停服务时，在服务器项目目录运行以下命令。

~~~bash
docker compose -p neurol-lab stop
~~~

验收方式见 [本地测试](LOCAL.md)。如需对外提供服务，请先核对实验室的网络使用规定，参考 [域名及 HTTPS 部署](DEPLOY.md)。
