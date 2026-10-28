"""Harness 组件管理：全部是普通文件，git 版本化。

组件（工作区/harness/ 下）：
  SYSTEM.md   系统提示
  TOOLS.md    工具使用说明
  MEMORY.md   经验档案（长期沉淀的 lessons）
  skills/*.md 技能文件
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

COMPONENTS = ["SYSTEM.md", "TOOLS.md", "MEMORY.md"]


def harness_dir(root: Path) -> Path:
    return root / "harness"


def read_components(root: Path) -> dict[str, str]:
    hd = harness_dir(root)
    out = {}
    for name in COMPONENTS:
        p = hd / name
        out[name] = p.read_text() if p.exists() else ""
    skills = {}
    sd = hd / "skills"
    if sd.exists():
        for p in sorted(sd.glob("*.md")):
            skills[f"skills/{p.name}"] = p.read_text()
    out.update(skills)
    return out


def context_text(root: Path) -> str:
    """把全部组件拼成给执行器的上下文文本。"""
    comps = read_components(root)
    parts = []
    for name, text in comps.items():
        if text.strip():
            parts.append(f"# [{name}]\n{text.strip()}")
    return "\n\n".join(parts)


def apply_edits(root: Path, edits: list[dict]) -> list[str]:
    """把 proposer 的 edits 应用到 harness 目录。返回改动的文件名列表。

    edit: {file, mode: append|replace|create, content}
    只允许写 harness/ 内的组件文件，防止越界写盘。
    """
    hd = harness_dir(root)
    changed = []
    for e in edits:
        rel = str(e.get("file", "")).lstrip("/")
        if rel not in COMPONENTS and not (rel.startswith("skills/") and rel.endswith(".md")):
            continue
        target = hd / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = e.get("mode", "append")
        content = str(e.get("content", ""))
        if mode == "replace" or not target.exists():
            target.write_text(content if content.endswith("\n") or not content else content + "\n")
        else:  # append
            old = target.read_text()
            sep = "" if old.endswith("\n") or not old else "\n"
            target.write_text(old + sep + content + ("" if content.endswith("\n") else "\n"))
        changed.append(rel)
    return changed


def snapshot(root: Path) -> Path:
    """把当前 harness 复制到 .snapshots/<n>，返回快照目录（用于试跑候选版）。"""
    hd = harness_dir(root)
    snaps = root / ".snapshots"
    snaps.mkdir(exist_ok=True)
    existing = sorted(snaps.iterdir())
    dest = snaps / f"s{len(existing):03d}"
    if hd.exists():
        shutil.copytree(hd, dest)
    else:
        dest.mkdir()
    return dest


def git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


def git_commit_harness(root: Path, message: str) -> str:
    git(root, "add", "harness")
    out = git(root, "commit", "-m", message)
    return git(root, "rev-parse", "--short", "HEAD") if "file" in out or "insert" in out or out else out


def init_workspace(root: Path) -> None:
    hd = harness_dir(root)
    (hd / "skills").mkdir(parents=True, exist_ok=True)
    for name, seed in [
        ("SYSTEM.md", "# 系统提示\n\n你是一个严谨的工程执行者。先读任务，再动手；产出必须能通过任务的检查命令。\n"),
        ("TOOLS.md", "# 工具说明\n\n在工作目录内完成任务，不要改动工作目录以外的文件。\n"),
        ("MEMORY.md", "# 经验档案\n\n（进化过程中沉淀的经验会追加到这里）\n"),
    ]:
        p = hd / name
        if not p.exists():
            p.write_text(seed)
    for d in ("tasks", "runs", "journal", "work"):
        (root / d).mkdir(exist_ok=True)
    if not (root / ".git").exists():
        git(root, "init", "-q")
        git(root, "config", "user.email", "openharness@local")
        git(root, "config", "user.name", "OpenHarness")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init workspace", )
