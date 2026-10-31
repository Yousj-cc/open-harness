"""配置加载：工作区根目录的 oh.toml。

格式示例见 examples/oh.toml。所有路径相对工作区根。
"""
from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

DEFAULTS = {
    "executor": "codex",
    "proposer": "",          # 空 = 与 executor 相同
    "timeout": 600,          # 单次执行器调用超时（秒）
    "max_proposals": 2,      # 每个任务最多提议几轮
    "max_calls": 40,         # 单次 run 的执行器调用预算闸门
    "executors": {},         # name -> {kind, command|base_url..., model, env_json}
}


def find_root(start: Path) -> Path:
    p = start.resolve()
    for cand in [p, *p.parents]:
        if (cand / "oh.toml").exists():
            return cand
    raise SystemExit(f"找不到 oh.toml（从 {start} 向上找过了）。先跑 evo init。")


def load(root: Path) -> dict:
    cfg = dict(DEFAULTS)
    with open(root / "oh.toml", "rb") as f:
        user = tomllib.load(f)
    cfg.update({k: v for k, v in user.items() if k != "executors"})
    cfg["executors"] = {**DEFAULTS["executors"], **user.get("executors", {})}
    cfg["root"] = root
    return cfg


def read_env_json(path: str | None) -> dict:
    """读一个 JSON 凭证文件（如第三方渠道的 config），只取连接所需字段，值不外泄。"""
    if not path:
        return {}
    p = Path(os.path.expanduser(path))
    if not p.exists():
        return {}
    data = json.loads(p.read_text())
    out = {}
    for k in ("base_url", "baseURL", "api_base", "api_key", "key", "token", "model"):
        if k in data:
            out[k] = data[k]
    # 第三方渠道类配置常见嵌套：{ "anthropic": {...} } / { "providers": [...] } 时取顶层能认的
    return out
