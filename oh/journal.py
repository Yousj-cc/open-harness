"""细节日志：把聊天/工作中的小细节结构化留存，跨上下文压缩不丢失。

存储：工作区/journal/YYYY-MM-DD.jsonl，每行一条
{ts, actor, kind, text, tags}
kind 建议：decision（决定）/ preference（偏好）/ detail（小细节）/
           event（事件）/ lesson（经验）/ quote（原话，逐字保留）
digest 生成分层摘要：先逐条全量（按 kind 分组、原样保留），
再附一页要点版。原文永远在 jsonl 里，摘要丢了也能重建。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path


def _today_file(root: Path) -> Path:
    return root / "journal" / (datetime.now().strftime("%Y-%m-%d") + ".jsonl")


def append(root: Path, actor: str, kind: str, text: str, tags: list[str] | None = None) -> dict:
    entry = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "actor": actor, "kind": kind, "text": text, "tags": tags or [],
    }
    p = _today_file(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_range(root: Path, days: int = 7) -> list[dict]:
    out = []
    jd = root / "journal"
    if not jd.exists():
        return out
    cutoff = datetime.now() - timedelta(days=days)
    for p in sorted(jd.glob("*.jsonl")):
        for line in p.read_text().splitlines():
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            try:
                if datetime.fromisoformat(e["ts"]) >= cutoff:
                    out.append(e)
            except Exception:
                out.append(e)
    return out


def search(root: Path, needle: str, days: int = 3650) -> list[dict]:
    return [e for e in read_range(root, days) if needle in e.get("text", "") or needle in " ".join(e.get("tags", []))]


def digest(root: Path, days: int = 7) -> str:
    entries = read_range(root, days)
    if not entries:
        return f"最近 {days} 天没有日志条目。"
    by_kind: dict[str, list[dict]] = {}
    for e in entries:
        by_kind.setdefault(e["kind"], []).append(e)
    lines = [f"# 细节日志摘要（最近 {days} 天，共 {len(entries)} 条）", ""]
    lines.append("## 要点版")
    for kind in ("decision", "preference", "lesson"):
        for e in by_kind.get(kind, [])[-10:]:
            lines.append(f"- [{kind}] {e['text']}")
    lines.append("")
    lines.append("## 全量版（按类型分组，原文保留）")
    for kind, items in by_kind.items():
        lines.append(f"\n### {kind}（{len(items)} 条）")
        for e in items:
            tags = f" #{' #'.join(e['tags'])}" if e.get("tags") else ""
            lines.append(f"- {e['ts']} [{e['actor']}] {e['text']}{tags}")
    return "\n".join(lines) + "\n"
