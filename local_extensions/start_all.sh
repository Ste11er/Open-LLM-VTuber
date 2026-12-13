#!/usr/bin/env bash
set -euo pipefail

BACKEND_DIR="/home/stella/Projects/Open-LLM-VTuber"
WEB_DIR="/home/stella/Projects/Open-LLM-VTuber-Web"
TRACKER_SCRIPT="/home/stella/Projects/karin-live2d/start_webcam_tracker.sh"

# Ensure Karin model entry is present in model_dict.json
"$BACKEND_DIR/.venv/bin/python" "$BACKEND_DIR/local_extensions/sync_local_setup.py"

PIDS=()
cleanup() {
  echo ""
  echo "[start_all] 正在停止所有服务..."
  for pid in "${PIDS[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "[1/3] 启动 Open-LLM-VTuber 后端 (http://localhost:12393)..."
(cd "$BACKEND_DIR" && exec "$BACKEND_DIR/.venv/bin/python" run_server.py) &
PIDS+=($!)

echo "[2/3] 启动外接摄像头实时面捕 (预览与表情面板: http://127.0.0.1:8765)..."
"$TRACKER_SCRIPT" --target open-llm --verbose &
PIDS+=($!)

# Wait briefly for backend HTTP server to listen
for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:12393/ >/dev/null 2>&1 || ss -tln 2>/dev/null | grep -q ':12393 '; then
    break
  fi
  sleep 0.5
done

echo "[3/3] 启动 Open-LLM-VTuber Electron 透明桌面客户端（默认直接进入 Pet Mode）..."
echo "      提示：使用 XWayland (--ozone-platform=x11) 以确保 KDE Plasma 6 下透明+置顶+鼠标穿透同时生效"
cd "$WEB_DIR"
"$WEB_DIR/node_modules/.bin/electron" "$WEB_DIR/out/main/index.js" \
  --pet \
  --enable-transparent-visuals \
  --ozone-platform=x11
