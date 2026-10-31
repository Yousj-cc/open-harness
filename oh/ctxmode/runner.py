"""沙盒执行与网页抓取：全量输出只落盘入库，回给调用方的只有摘要。"""
from __future__ import annotations

import subprocess
import urllib.request
from html.parser import HTMLParser


def run_command(cmd: str, timeout: int = 120, cwd: str | None = None) -> dict:
    """在子进程里跑命令，全量捕获 stdout+stderr（这正是'原始数据不进上下文'的关键）。"""
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           timeout=timeout, cwd=cwd)
        out = p.stdout or ""
        err = p.stderr or ""
        text = out + ("\n[stderr]\n" + err if err else "")
        return {"exit": p.returncode, "text": text, "timed_out": False}
    except subprocess.TimeoutExpired as e:
        text = (e.stdout or "") + (e.stderr or "") if isinstance(e.stdout, str) else ""
        return {"exit": -1, "text": text + f"\n[ctx] 命令超时（{timeout}s）被终止", "timed_out": True}


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            s = data.strip()
            if s:
                self.parts.append(s + " ")


def fetch_url(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "ctxmode/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        ctype = r.headers.get_content_type()
    text = raw.decode("utf-8", errors="replace")
    if "html" in ctype:
        ex = _TextExtractor()
        ex.feed(text)
        lines = [ln.strip() for ln in "".join(ex.parts).splitlines()]
        return "\n".join(ln for ln in lines if ln)
    return text
