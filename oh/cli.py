"""evo 命令行：init / run / race / note / digest / search / report / sync / status"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import config as C
from . import harness as H
from . import journal as J
from . import loop as L
from . import report as R
from . import tasks as T
from .executors import make_executor


def _root(args) -> Path:
    return C.find_root(Path(args.dir or "."))


def cmd_init(args):
    root = Path(args.dir or ".").resolve()
    root.mkdir(parents=True, exist_ok=True)
    if not (root / "oh.toml").exists():
        (root / "oh.toml").write_text(TOML_TEMPLATE)
    H.init_workspace(root)
    print(f"工作区已初始化：{root}")


def cmd_run(args):
    root = _root(args)
    cfg = C.load(root)
    executor = make_executor(args.executor or cfg["executor"], cfg)
    proposer = make_executor(cfg["proposer"] or args.executor or cfg["executor"], cfg)
    budget = L.Budget(int(cfg["max_calls"]))
    tasks = T.load_tasks(root)
    if args.task:
        tasks = [t for t in tasks if t["id"] == args.task]
    state = T.load_state(root)
    tasks.sort(key=lambda t: 0 if state.get(t["id"], {}).get("status") == "failed" else 1)  # 失败优先重练
    for t in tasks:
        rec = L.evolve_task(root, cfg, executor, proposer, t, budget)
        print(f"任务 {t['id']}：最终分数 {rec['final_score']}，采纳 {len(rec['adopted'])}，回滚 {len(rec['rejected'])}，调用 {budget.used}/{budget.max}")
        if budget.used >= budget.max:
            print("预算闸门已触发，停止。")
            break


def cmd_race(args):
    root = _root(args)
    cfg = C.load(root)
    budget = L.Budget(int(cfg["max_calls"]))
    names = [s.strip() for s in args.executors.split(",") if s.strip()]
    for t in T.load_tasks(root):
        if args.task and t["id"] != args.task:
            continue
        out = L.race_task(root, cfg, names, t, budget)
        w = out["winner"] or {}
        print(f"赛马 {t['id']}：胜者 {w.get('executor')} score={w.get('score')} 用时={w.get('exec_seconds')}s")


def cmd_note(args):
    root = _root(args)
    e = J.append(root, args.actor, args.kind, args.text, [s for s in (args.tags or "").split(",") if s])
    print(f"已记：{e['ts']} [{e['kind']}] {e['text']}")


def cmd_digest(args):
    root = _root(args)
    print(J.digest(root, days=args.days))


def cmd_search(args):
    root = _root(args)
    for e in J.search(root, args.needle):
        print(f"{e['ts']} [{e['actor']}/{e['kind']}] {e['text']}")


def cmd_report(args):
    root = _root(args)
    text = R.build_report(root)
    (root / "REPORT.md").write_text(text)
    print(text)


def cmd_sync(args):
    """把进化成果（技能 + 经验档案 + 系统提示要点）导成一个 Muse 技能。"""
    root = _root(args)
    target = Path(args.to).expanduser() if args.to else Path.home() / "workspace/custom-skills/open-harness-sync"
    target.mkdir(parents=True, exist_ok=True)
    comps = H.read_components(root)
    parts = ["---", "name: open-harness-sync",
             "description: Open Harness 进化沉淀的技能与经验，Muse 做程序/页面/运维任务前先读。",
             "---", "", "# Open Harness 同步：进化经验", ""]
    if comps.get("MEMORY.md"):
        parts.append(comps["MEMORY.md"])
    for name, text in comps.items():
        if name.startswith("skills/"):
            parts.append(f"\n# 技能 {name}\n\n{text}")
    (target / "SKILL.md").write_text("\n".join(parts))
    print(f"已同步到 {target}/SKILL.md")


def cmd_doctor(args):
    """执行器体检：命令在不在、API 通不通；--probe 真发一句测试话，
    能抓出『只会回罐头问候』的坏通道（如某些第三方中转线）。"""
    import shutil as _sh
    import tempfile
    import urllib.request as _u
    root = _root(args)
    cfg = C.load(root)
    for name, spec in cfg["executors"].items():
        kind = spec.get("kind", "command")
        if kind == "scripted":
            print(f"{name}（scripted）：OK（内置）")
            continue
        if kind == "api":
            from .executors import ApiExecutor
            ex = ApiExecutor(name, spec)
            status = "未配 base_url/model"
            if ex.base_url:
                try:
                    req = _u.Request(ex.base_url + "/models", headers={"Authorization": f"Bearer {ex.api_key}"})
                    with _u.urlopen(req, timeout=10) as r:
                        status = f"API 可达 HTTP {r.status}，model={ex.model}"
                except Exception as e:
                    status = f"API 不可达：{type(e).__name__}"
            print(f"{name}（api）：{status}")
            continue
        cmd0 = (spec.get("command") or "").split()[0] if spec.get("command") else ""
        found = _sh.which(cmd0)
        line = f"{name}（command）：命令 {cmd0} {'在 ' + found if found else '不在 PATH 上'}"
        if args.probe and found:
            ex = make_executor(name, cfg)
            with tempfile.TemporaryDirectory() as td:
                wd = Path(td)
                (wd / ".git").mkdir()
                res = ex.run("reply exactly DOCTOROK", wd, 90)
                ok = "DOCTOROK" in res["output"]
                line += f"；探活 {'通过（原样回了 DOCTOROK）' if ok else '失败：回复里没有 DOCTOROK，通道可能只会回罐头话或未登录'}"
        print(line)


def cmd_status(args):
    root = _root(args)
    cfg = C.load(root)
    print(f"工作区 {root}；执行器 {list(cfg['executors'])}；默认 {cfg['executor']}；预算 max_calls={cfg['max_calls']} max_proposals={cfg['max_proposals']}")
    print(f"任务 {len(T.load_tasks(root))} 个；日志近30天 {len(J.read_range(root, 30))} 条；git: {H.git(root, 'log', '--oneline', '-3')}")


TOML_TEMPLATE = '''# Open Harness 工作区配置
executor = "codex"
proposer = ""
timeout = 600
max_proposals = 2
max_calls = 40

[executors.codex]
kind = "command"
command = "codex exec --sandbox workspace-write -"

[executors.claude]
kind = "command"
command = "claude -p --dangerously-skip-permissions"
env_json = "~/.config/your-provider/config.json"
env_map = { base_url = "ANTHROPIC_BASE_URL", api_key = "ANTHROPIC_API_KEY" }

[executors.scripted]
kind = "scripted"
'''


def cmd_ctx(args):
    """上下文虚拟化（内置 ctxmode）：原始输出入库索引，只按需取回片段。

    用法与独立版 ctx 相同：evo ctx run/index/add/fetch/search/get/list/drop/stats
    数据默认落在当前目录的 .evo-context/（可用 --home 覆盖，写在子命令之前）。
    """
    from .ctxmode.cli import main as ctx_main
    rest = list(args.rest or [])
    if "--home" not in rest:
        rest = ["--home", os.path.join(os.getcwd(), ".evo-context")] + rest
    return ctx_main(rest)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="evo", description="Open Harness 通用自我进化工具")
    ap.add_argument("--dir", help="工作区目录（默认从当前目录向上找 oh.toml）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(fn=cmd_init)
    r = sub.add_parser("run"); r.add_argument("--task"); r.add_argument("--executor"); r.set_defaults(fn=cmd_run)
    rc = sub.add_parser("race"); rc.add_argument("--task"); rc.add_argument("--executors", required=True); rc.set_defaults(fn=cmd_race)
    n = sub.add_parser("note"); n.add_argument("text"); n.add_argument("--actor", default="muse")
    n.add_argument("--kind", default="detail"); n.add_argument("--tags", default=""); n.set_defaults(fn=cmd_note)
    d = sub.add_parser("digest"); d.add_argument("--days", type=int, default=7); d.set_defaults(fn=cmd_digest)
    s = sub.add_parser("search"); s.add_argument("needle"); s.set_defaults(fn=cmd_search)
    sub.add_parser("report").set_defaults(fn=cmd_report)
    sy = sub.add_parser("sync"); sy.add_argument("--to"); sy.set_defaults(fn=cmd_sync)
    dc = sub.add_parser("doctor"); dc.add_argument("--probe", action="store_true"); dc.set_defaults(fn=cmd_doctor)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    cx = sub.add_parser("ctx", help="上下文虚拟化：evo ctx run/search/stats ...（原始数据入库，只取片段）")
    cx.add_argument("rest", nargs=argparse.REMAINDER)
    cx.set_defaults(fn=cmd_ctx)
    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
