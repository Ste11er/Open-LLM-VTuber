#!/usr/bin/env python3
"""Merge local_extensions/custom_models.json into model_dict.json without losing upstream models."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_DICT_PATH = ROOT / "model_dict.json"
CUSTOM_MODELS_PATH = Path(__file__).resolve().parent / "custom_models.json"


def main() -> int:
    upstream = json.loads(MODEL_DICT_PATH.read_text(encoding="utf-8"))
    custom = json.loads(CUSTOM_MODELS_PATH.read_text(encoding="utf-8"))

    by_name = {entry["name"]: entry for entry in upstream}
    order = [entry["name"] for entry in upstream]

    for entry in custom:
        name = entry["name"]
        by_name[name] = entry
        if name not in order:
            order.append(name)

    merged = [by_name[name] for name in order]
    MODEL_DICT_PATH.write_text(
        json.dumps(merged, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"[sync_local_setup] 已同步 {len(custom)} 个本地模型到 {MODEL_DICT_PATH}（共 {len(merged)} 个模型）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
