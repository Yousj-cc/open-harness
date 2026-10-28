"""执行器插头：统一接口 run(prompt, workdir, timeout) -> {ok, output, seconds}。

三类：
- command：任何 CLI Agent（codex / claude / opencode / 任意命令模板）。
  prompt 经 stdin 传入；模板里 {workdir} 会被替换。env_json 指向凭证 JSON
  时，按 env_map 把字段映射成环境变量（值只进子进程环境，不落盘不打印）。
- api：直调 OpenAI 兼容 chat completions；任务须是「生成文件」型，
  模型按协议只回 JSON {"files": {path: content}, "notes": "..."}。
- scripted：测试/演示用，确定性行为（见 ScriptedExecutor）。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

from .config import read_env_json


class Result(dict):
    @property
    def ok(self):
        return self["ok"]


def _run_subprocess(cmd: list[str], cwd: Path, stdin_text: str, timeout: int, env: dict) -> Result:
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=cwd, input=stdin_text, capture_output=True,
                           text=True, timeout=timeout, env=env)
        out = (r.stdout or "") + ("\n[stderr]\n" + r.stderr if r.stderr else "")
        return Result(ok=r.returncode == 0, output=out[-20000:], seconds=round(time.time() - t0, 1),
                      returncode=r.returncode)
    except subprocess.TimeoutExpired:
        return Result(ok=False, output=f"[timeout after {timeout}s]", seconds=round(time.time() - t0, 1),
                      returncode=-1)
    except FileNotFoundError as e:
        return Result(ok=False, output=f"[command not found] {e}", seconds=0.0, returncode=-2)


class CommandExecutor:
    def __init__(self, name: str, spec: dict):
        self.name = name
        self.command = spec.get("command", "")
        self.env_json = spec.get("env_json")
        self.env_map = spec.get("env_map", {})  # json字段 -> 环境变量名

    def _env(self) -> dict:
        env = dict(os.environ)
        creds = read_env_json(self.env_json)
        for jf, env_name in self.env_map.items():
            if jf in creds:
                env[env_name] = str(creds[jf])
        return env

    def run(self, prompt: str, workdir: Path, timeout: int) -> Result:
        cmd = [part.replace("{workdir}", str(workdir)) for part in self.command.split()]
        if not cmd:
            return Result(ok=False, output="[empty command]", seconds=0.0, returncode=-2)
        return _run_subprocess(cmd, workdir, prompt, timeout, self._env())


class ApiExecutor:
    def __init__(self, name: str, spec: dict):
        self.name = name
        creds = read_env_json(spec.get("env_json"))
        self.base_url = (spec.get("base_url") or creds.get("base_url") or creds.get("api_base") or "").rstrip("/")
        self.api_key = spec.get("api_key") or creds.get("api_key") or creds.get("key") or creds.get("token") or ""
        self.model = spec.get("model") or creds.get("model") or ""

    def run(self, prompt: str, workdir: Path, timeout: int) -> Result:
        t0 = time.time()
        if not self.base_url or not self.model:
            return Result(ok=False, output="[api executor missing base_url/model]", seconds=0.0, returncode=-2)
        body = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system", "content": "你只输出一个 JSON 对象，不要代码块围栏：{\"files\": {\"相对路径\": \"文件内容\"}, \"notes\": \"说明\"}"},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
        }).encode()
        req = urllib.request.Request(self.base_url + "/chat/completions", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {self.api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read())
            text = data["choices"][0]["message"]["content"]
        except Exception as e:  # 网络/协议错误如实回传，不吞
            return Result(ok=False, output=f"[api error] {type(e).__name__}: {e}",
                          seconds=round(time.time() - t0, 1), returncode=-1)
        files = _extract_files(text)
        if files is None:
            return Result(ok=False, output="[api reply not parseable as files JSON]\n" + text[-2000:],
                          seconds=round(time.time() - t0, 1), returncode=1)
        for rel, content in files.items():
            target = (workdir / rel).resolve()
            if not str(target).startswith(str(workdir.resolve())):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        return Result(ok=True, output=f"[api wrote {len(files)} files] {list(files)[:8]}",
                      seconds=round(time.time() - t0, 1), returncode=0)


def _extract_files(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        i, j = text.find("{"), text.rfind("}")
        if i < 0 or j <= i:
            return None
        try:
            obj = json.loads(text[i:j + 1])
        except json.JSONDecodeError:
            return None
    files = obj.get("files")
    return files if isinstance(files, dict) else None


class ScriptedExecutor:
    """确定性测试执行者：行为由任务 JSON 的 scripted 字段驱动。

    scripted: {"magic": "短语", "good_files": {...}, "bad_files": {...}}
    当 harness 上下文包含 magic 短语时写 good_files，否则写 bad_files。
    用于无成本验证进化循环（坏壳跑不过检查，好经验被采纳后能过）。
    """

    def __init__(self, name: str, spec: dict):
        self.name = name
        self.context = ""

    def run(self, prompt: str, workdir: Path, timeout: int) -> Result:
        t0 = time.time()
        spec = {}
        marker = "[[SCRIPTED]]"
        if marker in prompt:
            try:
                spec = json.loads(prompt.split(marker, 1)[1].split("[[END]]", 1)[0])
            except Exception:
                spec = {}
        magic = spec.get("magic", "")
        context_part = prompt.split("# [任务]")[0]  # 只看 harness 上下文，不看任务正文
        good = bool(magic) and magic in context_part
        files = spec.get("good_files" if good else "bad_files", {})
        for rel, content in files.items():
            target = workdir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        return Result(ok=True, output=f"[scripted wrote {list(files)} magic_hit={bool(good)}]",
                      seconds=round(time.time() - t0, 2), returncode=0)


def make_executor(name: str, cfg: dict):
    spec = cfg["executors"].get(name)
    if spec is None:
        raise SystemExit(f"oh.toml 里没有执行器 {name!r} 的定义")
    kind = spec.get("kind", "command")
    if kind == "command":
        return CommandExecutor(name, spec)
    if kind == "api":
        return ApiExecutor(name, spec)
    if kind == "scripted":
        return ScriptedExecutor(name, spec)
    raise SystemExit(f"未知执行器类型 {kind!r}")
