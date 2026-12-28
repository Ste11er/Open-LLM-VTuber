#!/usr/bin/env bash
set -euo pipefail

BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WEB_DIR="/home/stella/Projects/Open-LLM-VTuber-Web"
TRACKER_SCRIPT="/home/stella/Projects/karin-live2d/start_webcam_tracker.sh"
PYTHON="$BACKEND_DIR/.venv/bin/python"
AGY_MODEL="${AGY_MODEL:-gemini-helium-low}"
AGY_BRIDGE_PORT="${AGY_BRIDGE_PORT:-18765}"
export NO_PROXY="127.0.0.1,localhost,${NO_PROXY:-${no_proxy:-}}"
export no_proxy="$NO_PROXY"

pet=false
tracker=false
for arg in "$@"; do
  case "$arg" in
    --pet) pet=true ;;
    --tracker) tracker=true ;;
    *) echo "Usage: $0 [--pet] [--tracker]" >&2; exit 2 ;;
  esac
done

cd "$BACKEND_DIR"
"$PYTHON" local_extensions/sync_local_setup.py

PIDS=()
cleanup() {
  trap - EXIT INT TERM
  for pid in "${PIDS[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_for_http() {
  local pid=$1 url=$2
  for _ in {1..60}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "Service exited before $url was ready" >&2
      return 1
    fi
    if curl -fs --max-time 2 "$url" >/dev/null; then
      return 0
    fi
    sleep 0.5
  done
  echo "Timed out waiting for $url" >&2
  return 1
}

echo "[Gemini] 启动 Antigravity 桥接 ($AGY_MODEL)..."
"$PYTHON" local_extensions/agy_openai_bridge.py --model "$AGY_MODEL" --port "$AGY_BRIDGE_PORT" &
bridge_pid=$!
PIDS+=("$bridge_pid")
wait_for_http "$bridge_pid" "http://127.0.0.1:$AGY_BRIDGE_PORT/health"

echo "[Gemini] 启动 Open-LLM-VTuber 后端 (http://localhost:12393)..."
"$PYTHON" run_server.py &
backend_pid=$!
PIDS+=("$backend_pid")

if $tracker; then
  echo "[Gemini] 启动摄像头实时面捕 (http://127.0.0.1:8765)..."
  "$TRACKER_SCRIPT" --target open-llm --verbose &
  PIDS+=($!)
fi

if $pet; then
  wait_for_http "$backend_pid" "http://localhost:12393/"
  echo "[Gemini] 启动 Electron Pet Mode..."
  cd "$WEB_DIR"
  "$WEB_DIR/node_modules/.bin/electron" "$WEB_DIR/out/main/index.js" \
    --pet --enable-transparent-visuals --ozone-platform=x11 &
  PIDS+=($!)
fi

wait -n "${PIDS[@]}"
