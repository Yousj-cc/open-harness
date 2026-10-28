"""进化循环：Propose → Probe → Adopt/Reject → Reflect。

对每个任务：
1. 用当前 harness 跑基线，评判打分；
2. 没过且还有提议额度：让 proposer 看着失败证据提 edits（改组件文件）；
3. 把 edits 应用到 harness，复跑同一任务：分数变好就采纳（git 提交，
   并把 lessons 追加进 MEMORY.md），没变好就从快照恢复（回滚）；
4. 全过程记 runs/*.json 与 journal，失败任务在 state 里标 failed，
   下一轮优先重练。
预算闸门：max_calls 统计本次命令内全部执行器调用（含 proposer），
超限立即停，不偷偷多烧。
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from . import harness as H
from . import journal as J
from . import tasks as T
from .executors import make_executor


class Budget:
    def __init__(self, max_calls: int):
        self.max = max_calls
        self.used = 0

    def take(self) -> bool:
        if self.used >= self.max:
            return False
        self.used += 1
        return True


def build_prompt(root: Path, task: dict) -> str:
    parts = [H.context_text(root), f"# [任务]\n{task['prompt']}"]
    if "scripted" in task:
        parts.append("[[SCRIPTED]]" + json.dumps(task["scripted"], ensure_ascii=False) + "[[END]]")
    return "\n\n".join(parts)


def run_once(root: Path, cfg: dict, executor, task: dict, tag: str, budget: Budget) -> dict:
    if not budget.take():
        return {"error": "budget_exhausted"}
    wd = T.prepare_workdir(root, task, tag)
    res = executor.run(build_prompt(root, task), wd, int(cfg["timeout"]))
    verdict = T.judge(wd, task)
    return {
        "executor": executor.name, "tag": tag, "workdir": str(wd),
        "exec_ok": res["ok"], "exec_seconds": res["seconds"],
        "exec_output_tail": res["output"][-1500:],
        "score": verdict["score"], "passed": verdict["passed"],
        "judge_detail_tail": verdict["detail"][-1500:],
    }


PROPOSE_TEMPLATE = """你是 harness 进化器。下面是当前 harness 组件与一次任务执行的失败证据。
只输出一个 JSON 对象，不要围栏：{"edits":[{"file":"SYSTEM.md|TOOLS.md|MEMORY.md|skills/xxx.md","mode":"append|replace","content":"..."}], "lessons":["经验一句话"], "rationale":"为什么这样改"}

约束：edits 只能改上面列出的文件；改动要小而准，针对失败原因；不要重写整个文件除非必要。

# 当前组件
{components}

# 任务
{task_prompt}

# 执行输出（尾部）
{exec_tail}

# 检查结果（尾部）
{judge_tail}
"""


def _parse_proposal(text: str) -> dict | None:
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        obj = json.loads(text[i:j + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(obj.get("edits"), list):
        return None
    return obj


def propose(root: Path, cfg: dict, proposer, task: dict, evidence: dict, budget: Budget) -> dict | None:
    if not budget.take():
        return None
    comps = H.read_components(root)
    comp_text = "\n\n".join(f"## {k}\n{v}" for k, v in comps.items())
    prompt = PROPOSE_TEMPLATE.replace("{components}", comp_text) \
        .replace("{task_prompt}", task["prompt"]) \
        .replace("{exec_tail}", evidence.get("exec_output_tail", "")) \
        .replace("{judge_tail}", evidence.get("judge_detail_tail", ""))
    if "scripted" in task and "propose_edits" in task["scripted"]:
        return {"edits": task["scripted"]["propose_edits"],
                "lessons": task["scripted"].get("propose_lessons", []),
                "rationale": "scripted proposer"}
    wd = root / "work" / "_propose"
    wd.mkdir(parents=True, exist_ok=True)
    res = proposer.run(prompt, wd, int(cfg["timeout"]))
    if not res["ok"]:
        return None
    return _parse_proposal(res["output"])


def _restore(root: Path, snap: Path) -> None:
    hd = H.harness_dir(root)
    shutil.rmtree(hd, ignore_errors=True)
    shutil.copytree(snap, hd)


def evolve_task(root: Path, cfg: dict, executor, proposer, task: dict, budget: Budget) -> dict:
    record = {"task": task["id"], "started": datetime.now().isoformat(timespec="seconds"),
              "attempts": [], "adopted": [], "rejected": []}
    tag = datetime.now().strftime("%H%M%S")
    base = run_once(root, cfg, executor, task, f"{tag}-base", budget)
    record["attempts"].append(base)
    best = base.get("score", 0.0)
    rounds = 0
    while not base.get("passed") and rounds < int(cfg["max_proposals"]) and "error" not in base:
        rounds += 1
        prop = propose(root, cfg, proposer, task, base, budget)
        if not prop:
            J.append(root, executor.name, "event", f"任务 {task['id']}：proposer 没给出可用的 edits，停止提议")
            break
        snap = H.snapshot(root)
        changed = H.apply_edits(root, prop["edits"])
        cand = run_once(root, cfg, executor, task, f"{tag}-p{rounds}", budget)
        record["attempts"].append(cand)
        if cand.get("score", 0.0) > best:
            lessons = prop.get("lessons", [])
            if lessons:
                H.apply_edits(root, [{"file": "MEMORY.md", "mode": "append",
                                      "content": "\n".join(f"- {l}" for l in lessons)}])
            sha = H.git_commit_harness(root, f"evolve {task['id']}: adopt {changed} ({prop.get('rationale','')[:60]})")
            record["adopted"].append({"files": changed, "lessons": lessons, "commit": sha})
            J.append(root, executor.name, "lesson",
                     f"任务 {task['id']} 采纳改进 {changed}：{prop.get('rationale','')}", tags=["evolve", task["id"]])
            best = cand["score"]
            base = cand
        else:
            _restore(root, snap)
            record["rejected"].append({"files": changed, "score": cand.get("score")})
            J.append(root, executor.name, "event",
                     f"任务 {task['id']}：候选改进 {changed} 没带来提升（{cand.get('score')}），已回滚", tags=["evolve"])
            base = cand if cand.get("score", 0) >= best else base
            break
    record["final_score"] = best
    record["finished"] = datetime.now().isoformat(timespec="seconds")
    out = root / "runs" / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{task['id']}.json"
    out.write_text(json.dumps(record, ensure_ascii=False, indent=1))
    state = T.load_state(root)
    st = state.setdefault(task["id"], {"attempts": 0, "history": []})
    st["attempts"] += len(record["attempts"])
    st["last_score"] = best
    st["status"] = "passed" if best >= 1.0 else "failed"
    st["history"].append({"at": record["finished"], "score": best,
                          "adopted": len(record["adopted"]), "run_file": out.name})
    T.save_state(root, state)
    return record


def race_task(root: Path, cfg: dict, names: list[str], task: dict, budget: Budget) -> dict:
    results = []
    for name in names:
        ex = make_executor(name, cfg)
        r = run_once(root, cfg, ex, task, f"race-{name}", budget)
        r["task"] = task["id"]
        results.append(r)
    results.sort(key=lambda r: (-(r.get("score") or 0), r.get("exec_seconds") or 1e9))
    winner = results[0] if results else None
    if winner:
        J.append(root, "race", "event",
                 f"赛马 任务 {task['id']}：胜者 {winner['executor']}（score {winner.get('score')}），"
                 f"参赛 {[r['executor'] for r in results]}", tags=["race", task["id"]])
    out = root / "runs" / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-race-{task['id']}.json"
    out.write_text(json.dumps({"task": task["id"], "results": results}, ensure_ascii=False, indent=1))
    return {"task": task["id"], "winner": winner, "results": results}
