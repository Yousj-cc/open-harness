# Open Harness（通用自我进化壳）

思路对齐 Google Research 的 Harness²（递归自我改进），但做了两点关键改造：

1. **执行器全平台通用**：不绑 Codex/OpenCode。任何能命令行调用的 Agent
   （Meta Muse、Codex、Claude Code、OpenCode、Gemini CLI、自写脚本……）和任何
   OpenAI 兼容的模型 API（DeepSeek、各类中转线、官方 API）都能当执行器，
   换执行器只改 `oh.toml` 一行。
2. **进化成果直接长在 Muse 身上**：被进化的组件全是通用文件
   （系统提示、技能、经验档案、工具说明），`evo sync` 一键导成 Muse
   技能，Muse 每次开工先读，进化等于给 Muse 本人升级。

工具本身纯 Python 标准库，零第三方依赖，Python 3.11+ 即可；
Linux / macOS / Windows 都能跑（Windows 下 check 命令走系统 shell，
任务里写命令时注意用本机可用的命令）。

## 平台支持矩阵

| 执行器 | 类型 | 状态 |
|---|---|---|
| Codex | command | 已实测拉起并收到完整 harness 提示；需要其自身配置的 API Key 环境变量，`evo` 会自动透传 |
| Claude Code | command | 适配器就绪；`evo doctor --probe` 可探活通道，只回固定问候之类的坏通道能被抓出 |
| 任意 CLI Agent | command | 模板可配：`command = "你的命令 {workdir}"`，prompt 走 stdin |
| 模型 API（OpenAI 兼容） | api | 已用本地 mock 服务实测全链路（回 JSON 写文件、评判通过） |
| scripted（确定性） | scripted | 内置，用于零成本验证进化循环与回归测试 |

## 进化循环

对每个任务：基线跑 → 评判（check 命令）→ 没过则 proposer 看着失败证据
提 edits → 应用到组件文件复跑 → 变好才采纳（git 提交 + 经验写入
MEMORY.md），没变好自动从快照回滚。全程有**预算闸门**（max_calls /
max_proposals），失败任务标记后**优先重练**，多执行器可**赛马**对比。

## 细节日志（抗上下文压缩）

`evo note` 把决定、偏好、小细节、原话结构化存进 `journal/*.jsonl`，
原文永久保留；`evo digest` 生成分层摘要（要点版 + 全量版），
`evo search 关键词` 随时检索。上下文被压缩后，细节从这里捞回来。

## 上下文虚拟化（evo ctx）

内置 ctxmode（自研 Context Mode）：执行器的原始输出、日志、文件不直接进
模型上下文，先全量落盘、切块进 SQLite FTS5 索引（trigram 分词，中文可搜），
模型只用搜索取回相关片段，需要原文再定点提取；`stats` 量化省下的 token。

```bash
evo ctx run "dmesg | tail -500"   # 沙盒跑命令，全量入库，只回一行摘要
evo ctx index big.log             # 文件入库
evo ctx search "动力单元故障"      # 只回命中片段
evo ctx get 3 --lines 120-140     # 定点取原文
evo ctx stats                     # 入库/取回/节省统计
```

数据默认落在当前目录 `.evo-context/`。独立版在
[context-mode](https://github.com/yousj666/context-mode) 仓库，本仓库内置同一份代码。

## 快速开始

```bash
cd 你的工作区
/path/to/open-harness/evo init        # 生成 oh.toml 与 harness/ 骨架
# 编辑 oh.toml 选执行器；把任务 JSON 放进 tasks/
evo run                               # 跑全部任务并进化（失败优先）
evo race --executors codex,claude     # 多执行器赛马
evo doctor --probe                    # 体检执行器（含坏通道探活）
evo report                            # 中文进化报告
evo sync                              # 成果同步进 Muse 技能库
evo note "用户不吃香菜" --kind preference
evo digest --days 7
```

## 安全边界

进化只改 harness 组件文件（系统提示/技能/经验/工具说明），不碰任务
工作区以外的东西；组件版本全部 git 留痕，可回滚；删数据等不可逆
操作不在工具能力范围内，仍按老规矩等用户单次确认。

## License

MIT + NO CLAUDE License (MITNC-1.0) — see [LICENSE](LICENSE). No Claude / Anthropic use permitted.
