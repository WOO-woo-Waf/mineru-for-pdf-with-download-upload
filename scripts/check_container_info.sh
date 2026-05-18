#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  source "$ENV_FILE"
  set +a
fi

CONTAINER_NAME="${1:-${MINERU_GPU_CONTAINER_NAME:-${MINERU_CONTAINER_BASENAME:-mineru-gpu-callback-service}-${MINERU_VERSION:-v0.2.0}}}"
TAIL_LINES="${TAIL_LINES:-200}"

section() {
  echo
  echo "==================== $1 ===================="
}

echo "[INFO] 容器名: $CONTAINER_NAME"
echo "[INFO] 当前主机: $(hostname)"
echo "[INFO] 当前时间: $(date '+%F %T %Z')"

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] 未找到 docker 命令，请先安装 Docker。" >&2
  exit 1
fi

if ! docker version >/dev/null 2>&1; then
  echo "[ERROR] 当前用户无法访问 Docker（可能需要 sudo 或加入 docker 组）。" >&2
  exit 1
fi

if ! docker inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
  echo "[ERROR] 容器不存在: $CONTAINER_NAME" >&2
  echo "[INFO] 当前容器列表："
  docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
  exit 1
fi

section "1) 运行状态"
docker ps -a --filter "name=^/${CONTAINER_NAME}$" --no-trunc --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.RunningFor}}\t{{.Ports}}'
docker inspect --format 'Status={{.State.Status}} Running={{.State.Running}} Paused={{.State.Paused}} Restarting={{.State.Restarting}} OOMKilled={{.State.OOMKilled}} ExitCode={{.State.ExitCode}} Pid={{.State.Pid}} StartedAt={{.State.StartedAt}} FinishedAt={{.State.FinishedAt}} RestartCount={{.RestartCount}}' "$CONTAINER_NAME"

section "2) 绑定了哪些 GPU"
echo "[inspect] HostConfig.DeviceRequests:"
docker inspect --format '{{json .HostConfig.DeviceRequests}}' "$CONTAINER_NAME"
echo "[inspect] 相关环境变量(NVIDIA/CUDA):"
docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$CONTAINER_NAME" | grep -E '^(NVIDIA_|CUDA_)' || true

if [[ "$(docker inspect --format '{{.State.Running}}' "$CONTAINER_NAME")" == "true" ]]; then
  echo "[container] nvidia-smi -L:"
  docker exec "$CONTAINER_NAME" sh -lc 'nvidia-smi -L || true'
  echo "[container] nvidia-smi compute-apps:"
  docker exec "$CONTAINER_NAME" sh -lc 'nvidia-smi --query-compute-apps=gpu_uuid,pid,process_name,used_memory --format=csv,noheader || true'
else
  echo "[WARN] 容器未运行，跳过容器内 GPU 查询。"
fi

section "3) 容器内在执行什么操作"
echo "[host] docker top:"
docker top "$CONTAINER_NAME" -eo pid,ppid,user,etime,pcpu,pmem,args || docker top "$CONTAINER_NAME"

if [[ "$(docker inspect --format '{{.State.Running}}' "$CONTAINER_NAME")" == "true" ]]; then
  echo "[container] ps -ef (前60行):"
  docker exec "$CONTAINER_NAME" sh -lc 'ps -ef | sed -n "1,60p"'
  echo "[container] 当前工作目录和启动命令:"
  docker exec "$CONTAINER_NAME" sh -lc 'pwd; echo "---"; cat /proc/1/cmdline | tr "\0" " " && echo'
else
  echo "[WARN] 容器未运行，跳过容器内进程详情。"
fi

section "4) 运行位置(宿主与容器路径)"
docker inspect --format 'Name={{.Name}} WorkDir={{.Config.WorkingDir}} LogPath={{.LogPath}}' "$CONTAINER_NAME"
echo "[inspect] 挂载(Mounts):"
docker inspect --format '{{range .Mounts}}{{println "- Source=" .Source " -> Destination=" .Destination " (RW=" .RW ")"}}{{end}}' "$CONTAINER_NAME"
echo "[inspect] 存储层路径(GraphDriver):"
docker inspect --format 'MergedDir={{.GraphDriver.Data.MergedDir}}' "$CONTAINER_NAME"
docker inspect --format 'UpperDir={{.GraphDriver.Data.UpperDir}}' "$CONTAINER_NAME"
docker inspect --format 'WorkDir={{.GraphDriver.Data.WorkDir}}' "$CONTAINER_NAME"

section "网络/端口"
docker inspect --format '{{json .NetworkSettings.Ports}}' "$CONTAINER_NAME"
docker inspect --format '{{range $k, $v := .NetworkSettings.Networks}}{{println "- Network=" $k " IP=" $v.IPAddress " Gateway=" $v.Gateway}}{{end}}' "$CONTAINER_NAME"

section "启动命令/资源限制"
docker inspect --format 'Entrypoint={{json .Config.Entrypoint}} Cmd={{json .Config.Cmd}}' "$CONTAINER_NAME"
docker inspect --format 'NanoCPUs={{.HostConfig.NanoCpus}} Memory={{.HostConfig.Memory}} ShmSize={{.HostConfig.ShmSize}} Runtime={{.HostConfig.Runtime}}' "$CONTAINER_NAME"

section "最近日志(尾部 ${TAIL_LINES} 行)"
docker logs --tail "$TAIL_LINES" "$CONTAINER_NAME" 2>&1 || true

section "完整 docker inspect(JSON)"
docker inspect "$CONTAINER_NAME"

echo
echo "[DONE] 容器诊断输出完成。"
