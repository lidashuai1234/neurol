#!/usr/bin/env bash
# 在已部署的 eeecho 项目目录执行。只切换业务代码和静态文件，不替换 .env 或数据卷。
set -euo pipefail
umask 077
package=/root/Neurol-Health-v3.tar.gz
root=/root/neurol-backups
base=(docker compose -p eeecho -f compose.yml)
overlay=(-f compose.neurol.yml)
fail() { echo "$*" >&2; exit 1; }
[[ -f compose.yml && -f .env && -d backend && -d frontend ]] ||
    fail "请先进入已有站点的 EchoMind-Web-Release 目录。"
[[ ! -L backend && ! -L frontend && ! -L compose.neurol.yml ]] ||
    fail "项目使用了符号链接，请人工核对挂载路径。"
for service in redis chromadb echomind frontend; do
    id=$("${base[@]}" ps -q "$service")
    [[ -n "$id" ]] || fail "$service 未运行，请先检查原站点。"
    if [[ $service == echomind ]]; then
        project_dir=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$id")
        [[ $(realpath "$project_dir") == "$(pwd -P)" ]] || fail "当前路径与正在运行的站点不一致。"
        configs=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$id")
    fi
done
mkdir -p "$root"
exec 9>"$root/neurol-update.lock"
flock -n 9 || fail "已有更新正在进行。"
backup=$(mktemp -d "$root/pre-multi.XXXXXXXX")
stage=$(mktemp -d "$root/next.XXXXXXXX")
[[ $(stat -c %d .) == "$(stat -c %d "$backup")" ]] || fail "备份目录与项目必须位于同一文件系统。"
if [[ $configs == *compose.neurol.yml* ]]; then
    [[ -f compose.neurol.yml ]] || fail "找不到当前部署使用的 compose.neurol.yml。"
    touch "$backup/overlay-active"
fi
mode=${1:-update}
case "$mode" in
    update)
        [[ -s $package ]] || fail "请先上传 $package"
        # 不在运行中的挂载目录里直接解压。用发布包中的权限，以便容器内普通用户读取。
        tar -xzpf "$package" -C "$stage" backend frontend compose.neurol.yml
        [[ -s $stage/backend/skills/medical/general_health/SKILL.md &&
           -s $stage/backend/api/main.py && -s $stage/backend/memory/conversation_memory.py &&
           -s $stage/frontend/dist/index.html && -s $stage/compose.neurol.yml ]] || fail "发布包不完整。"
        grep -Fq 'neurol-health-v3' "$stage/backend/api/main.py" || fail "后端版本与更新脚本不一致。"
        compgen -G "$stage/frontend/dist/assets/*.js" >/dev/null || fail "缺少前端脚本。"
        compgen -G "$stage/frontend/dist/assets/*.css" >/dev/null || fail "缺少前端样式。"
        "${base[@]}" -f "$stage/compose.neurol.yml" config -q
        touch "$stage/overlay-active"
        ;;
    rollback)
        from=${2:-}
        [[ $from =~ ^/root/neurol-backups/pre-multi\.[a-zA-Z0-9]+$ && -f $from/complete &&
           -d $from/backend && -d $from/frontend ]] || fail "请指定上次成功升级输出的备份目录。"
        cp -a "$from/backend" "$from/frontend" "$stage/"
        for file in compose.neurol.yml overlay-active; do
            if [[ -f $from/$file ]]; then cp -a "$from/$file" "$stage/"; fi
        done
        ;;
    *) fail "用法：bash deploy/update-neurol.sh [rollback 备份目录]" ;;
esac
# 前端容器 Started 后，Nginx 和反向代理可能仍在初始化。更新与回滚都检验真实 HTTP 入口。
wait_for_web() {
    local state=$1 kind=$2
    local deadline=$((SECONDS + 90)) attempts=0 reason="" endpoint="" http="" file="" rc=0
    local base_url=http://127.0.0.1:8088
    echo "等待 8088 上的前端和后端健康接口就绪，最多约 90 秒。"
    while (( SECONDS < deadline )); do
        attempts=$((attempts + 1))
        reason=""
        for endpoint in /api/python/health /; do
            if [[ $endpoint == / ]]; then file=served.html; else file=health.json; fi
            # 每次重新写入临时文件，丢弃连接重置前收到的半截响应。
            if http=$(curl -q --noproxy '*' -sS --connect-timeout 2 --max-time 4 \
                    -w '%{http_code}' "$base_url$endpoint" 2>"$state/curl.err" \
                    -o "$state/$file.tmp"); then
                if [[ $http != 200 || ! -s $state/$file.tmp ]]; then
                    reason="$endpoint HTTP $http 或响应为空"
                    break
                fi
            else
                rc=$?
                reason="$endpoint curl ($rc) $(<"$state/curl.err")"
                break
            fi
            if [[ $endpoint == /api/python/health ]]; then
                if ! grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"' "$state/$file.tmp"; then
                    reason="健康接口尚未返回 ok"
                    break
                fi
            elif [[ $kind == update ]] && ! cmp -s frontend/dist/index.html "$state/$file.tmp"; then
                reason="前端首页与发布包不一致，请检查静态文件挂载"
                break
            fi
            mv -f "$state/$file.tmp" "$state/$file" || return 1
        done
        if [[ -z $reason ]]; then
            echo "前端首页和 /api/python/health 均已就绪（第 $attempts 次检查）。"
            return 0
        fi
        if (( attempts == 1 || attempts % 5 == 0 )); then
            echo "正在等待，第 $attempts 次检查：$reason" >&2
        fi
        sleep 2
    done
    echo "等待超时，最后一次检查：$reason" >&2
    return 1
}

verify_release() {
    # 使用项目已有的 Python 容器解析 JSON，无需在 ECS 安装 jq。不能只查工具名，
    # 因为旧版升级角色的 tool_scope 已经包含 search_knowledge_base。
    "${base[@]}" "${overlay[@]}" exec -T echomind python -c '
import json, sys
health = json.load(sys.stdin)
if health.get("mode") != "medical":
    sys.exit("当前没有运行医疗模式。")
if health.get("reply_generation_enabled") is not True:
    sys.exit("未启用模型回复，请核对 .env。")
if health.get("release") != "neurol-health-v3" or health.get("skill_count", 0) < 5:
    sys.exit("版本或 Skill 数量不符，请核对业务代码挂载。")
if "escalation_0" not in health.get("agents", {}):
    sys.exit("未加载紧急升级岗位。")
for name in ("general_health_0", "triage_0", "medication_0", "appointment_0"):
    loaded = health.get("agents", {}).get(name, {}).get("available_tools", [])
    if not {"lookup_medical_reference", "search_knowledge_base"}.issubset(loaded):
        sys.exit(name + " 未加载新版双工具，请核对业务代码挂载。")
print("neurol-health-v3 校验通过。通用健康、分诊、用药、挂号均已加载双工具，急症升级已就绪，模型回复开关已启用。")
' < "$1/health.json"
}

restart_app() {
    local state=$1 kind=$2
    local -a compose=("${base[@]}")
    if [[ -f $state/overlay-active ]]; then compose+=("${overlay[@]}"); fi
    local -a opts=(up -d --no-build --pull never --no-deps --force-recreate)
    "${compose[@]}" "${opts[@]}" --wait --wait-timeout 240 echomind || return 1
    "${compose[@]}" "${opts[@]}" frontend || return 1
    wait_for_web "$state" "$kind" || return 1
}
restore() {
    trap - ERR INT TERM
    echo "切换失败，正在恢复旧目录和服务。备份位置 $backup" >&2
    mkdir -p "$stage/failed"
    for file in backend frontend compose.neurol.yml; do
        if [[ -e $backup/$file ]]; then
            if [[ -e $file ]]; then mv "$file" "$stage/failed/"; fi
            mv "$backup/$file" .
        elif [[ $file == compose.neurol.yml && -e $backup/no-overlay-file && -e $file ]]; then
            mv "$file" "$stage/failed/"
        fi
    done
    restart_app "$backup" rollback || fail "旧文件已恢复，启动异常。请检查 docker compose -p eeecho -f compose.yml ps。"
    fail "旧版已恢复。请查看上方报错。"
}
echo "本次备份目录 $backup"
if [[ ! -f compose.neurol.yml ]]; then touch "$backup/no-overlay-file"; fi
trap restore ERR INT TERM
for file in backend frontend compose.neurol.yml; do
    if [[ -e $file ]]; then mv "$file" "$backup/"; fi
    if [[ -e $stage/$file ]]; then mv "$stage/$file" .; fi
done
restart_app "$stage" "$mode" || restore
if [[ $mode == update ]]; then
    verify_release "$stage" || restore
fi
touch "$backup/complete"
trap - ERR INT TERM
echo "应用切换成功，请刷新 https://eeecho.cn/ 并验证一轮真实咨询。"
echo "需要撤销本次切换时执行 bash deploy/update-neurol.sh rollback $backup"
