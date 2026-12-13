#!/usr/bin/env bash
set -euo pipefail

BACKEND_DIR="/home/stella/Projects/Open-LLM-VTuber"
WEB_DIR="/home/stella/Projects/Open-LLM-VTuber-Web"

echo "=== 更新 Open-LLM-VTuber 后端 (upstream/main) ==="
cd "$BACKEND_DIR"
git checkout -- model_dict.json
git fetch upstream main
git rebase upstream/main
"$BACKEND_DIR/.venv/bin/python" "$BACKEND_DIR/local_extensions/sync_local_setup.py"

echo "=== 更新 Open-LLM-VTuber-Web 前端 ==="
cd "$WEB_DIR"
UPSTREAM_REMOTE="upstream"
if ! git remote get-url upstream >/dev/null 2>&1; then
  UPSTREAM_REMOTE="origin"
fi
git fetch "$UPSTREAM_REMOTE" main
git rebase "$UPSTREAM_REMOTE/main"
npm run build

echo "=== 更新完成，本地卡琳模型与面捕接口均已保留 ==="
