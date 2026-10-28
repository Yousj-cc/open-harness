"""人话报告（中文）：进化到第几代、各任务状态、采纳/回滚记录、经验条数。"""
from __future__ import annotations

import json
from pathlib import Path

from . import harness as H
from . import journal as J
from . import tasks as T


def build_report(root: Path) -> str:
    lines = ["# Open Harness 进化报告", ""]
    log = H.git(root, "log", "--oneline", "-15")
    gens = [l for l in log.splitlines() if l]
    lines.append(f"## 版本（git）共 {len(gens)} 条记录，最新在前")
    lines += [f"- {l}" for l in gens[:10]] or ["- （暂无）"]
    lines.append("")
    lines.append("## 任务状态")
    state = T.load_state(root)
    tasks = T.load_tasks(root)
    if not tasks:
        lines.append("- （还没有任务）")
    for t in tasks:
        st = state.get(t["id"], {})
        status = st.get("status", "未跑")
        lines.append(f"- {t['id']}（{t.get('title','')}）：{status}，历史最佳分数 {st.get('last_score', '-')}，累计尝试 {st.get('attempts', 0)} 次")
    failed = [tid for tid, st in state.items() if st.get("status") == "failed"]
    if failed:
        lines.append(f"\n待重练（失败优先）：{', '.join(failed)}")
    lines.append("")
    lines.append("## 最近运行")
    runs = sorted((root / "runs").glob("*.json"))[-8:]
    if not runs:
        lines.append("- （暂无运行记录）")
    for p in runs:
        try:
            r = json.loads(p.read_text())
        except Exception:
            continue
        if "final_score" in r:
            lines.append(f"- {p.name}：任务 {r['task']}，最终分数 {r['final_score']}，采纳 {len(r.get('adopted', []))} 次，回滚 {len(r.get('rejected', []))} 次")
        elif "results" in r:
            w = r["results"][0] if r["results"] else {}
            lines.append(f"- {p.name}：赛马 {r['task']}，胜者 {w.get('executor')}（{w.get('score')}）")
    lines.append("")
    entries = J.read_range(root, days=30)
    lessons = [e for e in entries if e["kind"] == "lesson"]
    lines.append(f"## 经验沉淀：近 30 天 {len(lessons)} 条")
    for e in lessons[-10:]:
        lines.append(f"- {e['ts'][:10]} {e['text']}")
    return "\n".join(lines) + "\n"
