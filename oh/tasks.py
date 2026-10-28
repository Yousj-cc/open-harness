"""任务与评判。

任务定义（工作区/tasks/*.json）：
{
  "id": "fizzbuzz",
  "title": "写 fizzbuzz.py",
  "prompt": "任务正文……",
  "setup_files": {"test_x.py": "..."},     # 跑之前放进工作目录（如测试文件）
  "check": "python3 -m pytest -q",          # 检查命令，退出码 0 = 通过
  "scripted": {...}                          # 可选，给 scripted 执行器用
}
运行状态存 tasks/state.json：每个任务的 attempts / last_score / status / history。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path


def load_tasks(root: Path) -> list[dict]:
    out = []
    for p in sorted((root / "tasks").glob("*.json")):
        if p.name == "state.json":
            continue
        t = json.loads(p.read_text())
        t["_file"] = p.name
        out.append(t)
    return out


def load_state(root: Path) -> dict:
    p = root / "tasks" / "state.json"
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(root: Path, state: dict) -> None:
    (root / "tasks" / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1))


def prepare_workdir(root: Path, task: dict, tag: str) -> Path:
    wd = root / "work" / f"{task['id']}--{tag}"
    if wd.exists():
        shutil.rmtree(wd)
    wd.mkdir(parents=True)
    for rel, content in task.get("setup_files", {}).items():
        target = wd / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    # 有些执行器（如 Codex）要求工作目录是 git 仓库，统一初始化（无副作用）
    subprocess.run(["git", "init", "-q"], cwd=wd, capture_output=True)
    return wd


def judge(workdir: Path, task: dict, timeout: int = 300) -> dict:
    check = task.get("check", "")
    if not check:
        return {"score": 0.0, "passed": False, "detail": "[no check command]"}
    t0 = time.time()
    try:
        r = subprocess.run(check, shell=True, cwd=workdir, capture_output=True, text=True, timeout=timeout)
        detail = ((r.stdout or "") + ("\n" + r.stderr if r.stderr else ""))[-4000:]
        return {"score": 1.0 if r.returncode == 0 else 0.0, "passed": r.returncode == 0,
                "detail": detail, "seconds": round(time.time() - t0, 1)}
    except subprocess.TimeoutExpired:
        return {"score": 0.0, "passed": False, "detail": f"[check timeout {timeout}s]"}
