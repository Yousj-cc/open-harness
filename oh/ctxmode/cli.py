"""ctx 命令行：run / index / add / fetch / search / get / list / drop / stats。

设计原则：除了 search/get 主动取回的内容，任何命令的输出都只有摘要，
原始数据一律留在本地索引里——省的就是这部分上下文。
"""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .runner import fetch_url, run_command
from .store import Store, est_tokens


def _open(args) -> Store:
    return Store(getattr(args, "home", None))


def cmd_run(args) -> int:
    cmd = " ".join(args.cmd)
    res = run_command(cmd, timeout=args.timeout)
    st = _open(args)
    sid = st.add_source("command", cmd, res["text"])
    lines = res["text"].count("\n") + (1 if res["text"] else 0)
    out = (f"[ctx] exit={res['exit']} lines={lines} chars={len(res['text'])} "
           f"约{est_tokens(res['text'])} tokens 已入库 source #{sid}\n"
           f"[ctx] 需要细节：ctx search \"关键词\" --source {sid}；看原文：ctx get {sid}")
    print(out)
    st.bump_returned(len(out))
    st.close()
    return 0 if res["exit"] == 0 else 1


def cmd_index(args) -> int:
    st = _open(args)
    for path in args.files:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        sid = st.add_source("file", path, text)
        print(f"[ctx] {path}：{len(text)} 字符，约{est_tokens(text)} tokens → source #{sid}")
    st.close()
    return 0


def cmd_add(args) -> int:
    text = sys.stdin.read()
    st = _open(args)
    sid = st.add_source("stdin", args.label, text)
    print(f"[ctx] stdin（{args.label}）：{len(text)} 字符 → source #{sid}")
    st.close()
    return 0


def cmd_fetch(args) -> int:
    text = fetch_url(args.url)
    st = _open(args)
    sid = st.add_source("url", args.url, text)
    out = f"[ctx] {args.url}：正文 {len(text)} 字符，约{est_tokens(text)} tokens → source #{sid}"
    print(out)
    st.bump_returned(len(out))
    st.close()
    return 0


def cmd_search(args) -> int:
    st = _open(args)
    rows = st.search(args.query, limit=args.limit, source_id=args.source)
    if not rows:
        print("[ctx] 无命中")
        st.close()
        return 0
    parts = []
    for r in rows:
        snip = " ".join(r["snip"].split())
        parts.append(f"— source #{r['source_id']}（{r['kind']}:{r['label']}）块{r['chunk_idx']}：{snip}")
    out = "\n".join(parts)
    print(out)
    st.bump_returned(len(out))
    st.close()
    return 0


def cmd_get(args) -> int:
    st = _open(args)
    src = st.get_source(args.id)
    if not src:
        print(f"[ctx] source #{args.id} 不存在")
        st.close()
        return 1
    text = src["raw_text"]
    if args.lines:
        a, b = args.lines.split("-", 1)
        ls = text.splitlines()
        text = "\n".join(ls[int(a) - 1:int(b)])
    print(text)
    st.bump_returned(len(text))
    st.close()
    return 0


def cmd_list(args) -> int:
    st = _open(args)
    for s in st.list_sources(limit=args.limit):
        print(f"#{s['id']} [{s['kind']}] {s['label']} — {s['raw_chars']} 字符 / {s['n_chunks']} 块")
    st.close()
    return 0


def cmd_drop(args) -> int:
    st = _open(args)
    ok = st.drop_source(args.id)
    print(f"[ctx] source #{args.id} {'已删除' if ok else '不存在'}")
    st.close()
    return 0 if ok else 1


def cmd_stats(args) -> int:
    st = _open(args)
    s = st.stats()
    print(f"数据源 {s['sources']} 个 / {s['chunks']} 块 / 原始 {s['raw_chars']} 字符"
          f"（约 {s['indexed_tokens']} tokens）")
    print(f"已取回 {s['returned_chars']} 字符（约 {s['returned_tokens']} tokens）")
    print(f"估算省下 {s['saved_tokens']} tokens（{s['saved_pct']}%）")
    st.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ctx", description="上下文虚拟化：原始数据入库索引，只按需取回片段")
    ap.add_argument("--home", help="数据目录（默认 ~/.context-mode 或 $CTX_HOME）")
    ap.add_argument("--version", action="version", version=f"ctxmode {__version__}")
    sub = ap.add_subparsers(dest="sub", required=True)

    p = sub.add_parser("run", help="沙盒执行命令，全量输出入库，只回摘要")
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("cmd", nargs=argparse.REMAINDER)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("index", help="把文件内容入库索引")
    p.add_argument("files", nargs="+")
    p.set_defaults(fn=cmd_index)

    p = sub.add_parser("add", help="从 stdin 读入内容入库（--label 命名）")
    p.add_argument("--label", default="manual")
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser("fetch", help="抓取网页正文入库索引")
    p.add_argument("url")
    p.set_defaults(fn=cmd_fetch)

    p = sub.add_parser("search", help="全文检索，只回相关片段")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--source", type=int)
    p.set_defaults(fn=cmd_search)

    p = sub.add_parser("get", help="按 id 取原文（可 --lines 起-止 只取行段）")
    p.add_argument("id", type=int)
    p.add_argument("--lines")
    p.set_defaults(fn=cmd_get)

    p = sub.add_parser("list", help="列出已入库的数据源")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("drop", help="删除某个数据源")
    p.add_argument("id", type=int)
    p.set_defaults(fn=cmd_drop)

    p = sub.add_parser("stats", help="上下文节省统计")
    p.set_defaults(fn=cmd_stats)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
