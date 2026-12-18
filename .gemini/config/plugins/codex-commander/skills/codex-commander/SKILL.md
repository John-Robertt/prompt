---
name: codex-commander
description: >-
  Global orchestration runbook for delegating bounded complex implementation,
  refactoring, complex tests, deep root-cause debugging, architecture critique,
  and independent cross-model evidence reviews to the local `codex` CLI while
  keeping direction, severity triage, gate sign-off, verification, human-facing
  prose, and Git commit/release authority strictly in the primary agent.
  Activate whenever preparing, running, resuming, or reviewing a local Codex
  delegation across any repository.
---

# 主控调度 Codex 协作规程（`codex-commander`）

本规程定义主控代理与本地 `codex` CLI（命令行工具）的跨项目分工与执行流程。两者按各自优势配合：**主控负责锁定目标、切分范围、判断优先级、决定推进节奏、撰写面向人内容并执行 Git 提交；Codex 负责在锁定边界内完成多文件代码落地，或以只读独立视角提供可复现的事实证据。**

---

## 1. 协作场景与参数映射

主控通过同级脚本 [codex_run.py](./scripts/codex_run.py) 调用 `codex`，按任务类型传入对应的权限沙盒（`--sandbox`）与推理深度（`--effort`）：

| 协作场景 | 传入 `codex_run.py run` 的核心参数 | 产出与主控后续动作 |
| --- | --- | --- |
| **边界已锁定的复杂实现、多文件重构、复杂单元测试** | `--sandbox workspace-write --effort high` | 在目标工作区留下未提交代码与四段式报告；主控审阅 `git diff` 并运行测试验收，需要局部修正时执行 `resume` |
| **两路互不重叠的并行开发** | `--sandbox workspace-write --effort high --worktree` | 仅用于 Git 仓库持久会话；Codex 在独立 Git 工作树中写入，主控检查返回的 `worktree_path` 差异、合并并清理工作树 |
| **疑难根因排查、架构评审、发布前独立证据审查** | `--sandbox read-only --ephemeral --effort xhigh` | 只读且无状态会话（`--ephemeral`），确保零历史上下文影响；输出带触发前提标签的客观证据与建议级别，由主控核实并定级 |

**环境受阻时的继续方式**：派单前先执行 `check` 自检。当本机未安装 `codex`、鉴权失效、配额耗尽、单次范围超时或命中上游内容风控拦截时，主控将审查与排障任务改按纯接口/状态机视角拆分，或直接转交全新的只读 `research` 子代理完成；开发任务由主控直接完成，并在回复中说明调整原因。

---

## 2. 派单四原则

### 原则一：锁定单一焦点，按内聚子域切分审查范围
- **做法**：派单前先明确本单唯一目标、核心接口或数据结构以及本地验收命令。面对跨多模块的大型仓库审查，主控按高内聚子域拆分成单次可独立完成的任务单（通常 1–3 个关联模块）。
- **目的**：让 Codex 把推理算力集中在当前主要矛盾上，产出更精准，同时保持单次执行时长可控。

### 原则二：用文件白名单划定范围，透传项目约束
- **做法**：开发单精确列出允许修改的文件或目录清单，并写入当前仓库 `AGENTS.md` 中的专属约束（如目录隔离、只读外部资产、验收命令）。Codex 在范围外顺带发现的问题，只需附证据写入回报，交由主控另行安排。
- **目的**：使改动范围与授权范围严格一致，也让本规程可直接复用于任意仓库。

### 原则三：显式锁定最小权限，决策与提交归主控
- **做法**：每次调用都显式传入 `--sandbox` 与 `--effort`；模型默认继承 `~/.codex/config.toml`，仅在用户或项目明确指定时使用 `--model` 或 `CODEX_MODEL` 覆盖。方向与优先级决策、阶段放行、面向人文档撰写，以及 `git commit / tag / push`、不可逆数据操作和 `.env`/私钥处理，始终由主控完成。
- **目的**：操作系统级沙盒提供硬权限边界，由主控统筹判断与提交可确保全局目标优先于局部优化。

### 原则四：明确轮次边界，开发遇歧义即停，审查只交证据
- **开发单收敛边界**：遇到需求歧义、隐含跨边界依赖或真实约束冲突时，Codex 立即带证据停手并回报主控裁决。同一开发单按「**1 轮首做 + 至多 1 轮 `resume` 定向纠偏**」执行（主控核对返回 JSON 中的 `rounds` 字段）；两轮后仍未收敛时，由主控接管或重新拆单。
- **审查单收敛边界**：同一阶段的独立证据审查默认执行 **1 轮**。主控筛选并修完确认的阻断项、亲自跑通回归测试与对应反例后，直接决定推进下一阶段；仅当修复改动了核心公共契约或高风险架构路径时，主控才可追加 **至多 1 次严格限定于本次改动差异（`git diff`）的定点复核**，复核完成后由主控最终定夺。
- **审查单只传递纯事实**：审查任务单只放入改动范围、文件路径、报错日志与待核验焦点，不夹带主控初步结论，避免诱导迎合；任务单要求 Codex 输出可复现证据、触发前提与建议级别，最终定级与阶段放行由主控完成。

---

## 3. 暂存目录与任务单骨架

任务单、事件日志（JSONL，按行分隔的 JSON）、会话元数据与报告全部保存在当前会话私有暂存目录 `<scratch>/codex/<task_id>/`（例如 `<appDataDir>/brain/<conversation-id>/scratch/codex/<task_id>/`），保持目标项目仓库干净。

### 任务单骨架（写入 `<scratch>/codex/<task_id>/brief.md`）

```markdown
- 目标与接口：<本单唯一交付目标、核心签名或待核验的业务焦点>
- 允许改动范围与项目约束：<精确文件/目录白名单，或“只读证据审查”；附当前仓库的目录隔离与只读资产约束。范围外发现附证据写入回报>
- 客观事实与验真：<需满足的不变量与本地验收命令；审查/排障单附改动范围、日志、报错与核验焦点等纯事实材料>
- 停损与回报：<遇歧义或超范围立即带证据停手回报；审查单每条发现须在证据前标注触发前提（[正常路径可达] / [外部输入可达] / [人工篡改构造]）与建议级别，由主控核实定级；面向人文档更新与 Git 提交留待主控验收后完成>
```

---

## 4. 脚本调用、产出与失败续接

同级纯 Python 3 标准库脚本 [codex_run.py](./scripts/codex_run.py) 负责命令行封装：显式透传沙盒与推理参数、识别 Git 状态（`git` / `not_git` / `error`）、分离 stdout JSONL 与 stderr 日志、清理超时进程组、提取 `thread_id` 与 `worktree_path`，并将结构化 JSON 结果输出到 stdout。

### 标准命令

```bash
SCRIPT="<本 SKILL.md 所在目录>/scripts/codex_run.py"
OUT="<scratch>/codex/<task_id>"

# 1. 环境与仓库自检
python3 "$SCRIPT" check --cwd .

# 2. 开发 / 重构 / 复杂单元测试（每次 run 使用独立新目录，可先在其中写好 brief.md）
python3 "$SCRIPT" run --cwd . --out-dir "$OUT" \
  --sandbox workspace-write --effort high --brief "$OUT/brief.md"

#    两路互不重叠并行开发时，换新目录并追加 --worktree（仅 Git 仓库可用）：
python3 "$SCRIPT" run --cwd . --out-dir "${OUT}_wt" \
  --sandbox workspace-write --effort high --worktree --brief "${OUT}_wt/brief.md"

# 3. 开发单定向纠偏（沿用 $OUT/meta.json 的 thread_id、sandbox 与目录，限 1 轮）
python3 "$SCRIPT" resume --out-dir "$OUT" \
  --prompt "主控复核发现以下具体问题，请仅修正这几处并保持其余不变：..."

#    需要切换沙盒或在全新目录按 thread_id 续聊时，显式传入 --sandbox（及 --cwd / --thread-id）：
python3 "$SCRIPT" resume --out-dir "${OUT}_ext" --sandbox read-only --cwd . --thread-id "<tid>" \
  --prompt "..."

# 4. 根因排查 / 架构评审 / 独立代码与业务证据审查（只读无状态 + xhigh）
python3 "$SCRIPT" run --cwd . --out-dir "${OUT}_audit" \
  --sandbox read-only --ephemeral --effort xhigh --brief "${OUT}_audit/brief.md"
```

- **可选参数**：`--model <name>`（或环境变量 `CODEX_MODEL`）覆写默认模型；`--effort low|medium|high|xhigh` 设置推理深度；`--timeout <sec>` 设置非负超时秒数（默认 `900`，`0` 表示不限）；`--prompt "<文本>"` 可替代 `--brief <文件>`。
- **并发方式**：同一工作区同一时刻保持单写；只读无状态审查可按不重叠子域并行，也可与主控检查并行。

### 产出与失败续接点

| 子命令 | 正常产出（stdout JSON 关键字段与落盘文件） | 失败时停在哪里、如何继续 |
| --- | --- | --- |
| `check` | `ok`、`available`、`version`、`git_status`、`worktree_supported`、`model_source` | `ok: false`（退出码 `2`）表示未安装或环境异常，按 §1 转交只读 `research` 子代理或由主控直做 |
| `run` | `ok`、`rounds`、`thread_id`、`worktree_status` / `worktree_path`、`report_path`、`report_source`、`errors`；落盘 `brief.md`、`events.jsonl`、`stderr.log`、`report.md`、`meta.json`（持久会话另写 `thread_id.txt`） | ① 参数错误、目录占用、锁冲突或 Git 探测异常直接返回退出码 `2`，修正参数或换新 `--out-dir` 后重跑；② 超时返回退出码 `124`（已清理整个进程组），先查 `stderr.log` 与 `events.jsonl`，缩小范围或调高 `--timeout` 后用新目录重跑；③ `--worktree` 结束后若 `worktree_status` 非 `detected`，结合 `worktree_paths` 与 `git worktree list` 确认目录归属后再处理 |
| `resume` | `ok`、`attempt`、`rounds`、`sandbox`、`thread_id`、`report_path`、`errors`；每次尝试独立落盘 `prompt_a<N>.md`、`events_a<N>.jsonl`、`stderr_a<N>.log`、`report_a<N>.md` 并原子更新 `meta.json` | 失败时保留 `meta.json` 中原先已确认的 `thread_id`、`cwd` 与 `sandbox`，仅追加 `last_*` 诊断字段；排查 `stderr_a<N>.log` 排除环境故障后可重试，若属方案偏差且已满 1 轮则由主控接管或重新拆单 |

---

## 5. 回报格式与主控验收分流

1. **结构化纯事实回报**：
   - **开发单**固定回报四段：`改动清单与摘要` / `关键取舍与边界` / `实跑验证结果` / `范围外发现与遗留风险`。
   - **审查与排障单**回报 5 列表：
     `| 建议级别 (P0/P1/P2) | 文件与行号 | [触发前提] 证据与问题 | 具体修法 | 建议时机 |`
     项目另有专属分级口径（如四象限 `Q1–Q4`）时，在任务单中指定为“建议象限”。每条发现的「证据与问题」首处须标注触发前提：
     - **`[正常路径可达]`**：正常调用与真实使用流程即可触发；
     - **`[外部输入可达]`**：外部文件、网络消息或命令行参数传入即可触发；
     - **`[人工篡改构造]`**：需手动修改内部序列化快照、受控报告或私有状态才可构造。
2. **主控亲验并独立完成三级分流**：
   - 收到开发回报后，主控审阅 `git diff`（使用 `--worktree` 时核查 `worktree_path`）并亲自运行验收命令。
   - 收到审查回报后，主控逐条对照源码或实测核实真伪，依据全局目标与真实影响面决定最终归属：
     - **当轮修复（阻断项）**：当前交付目标下属于 `[正常路径可达]` 或 `[外部输入可达]`，且引发真实正确性错误、安全风险、数据损坏或已有契约回归的问题；
     - **归档延后（待修清单）**：`[人工篡改构造]` 类对抗边界、与本轮目标无关的历史局限，或改动成本高于当前收益的局部加固；
     - **直接舍弃**：缺乏真实影响面的过度防御或纯风格偏好。
   - 增量复核中只核验本轮修复是否闭环且无新回归，保持既定分级口径稳定；主控验收完成后即拍板进入下一阶段。
3. **主控统一完成对外表达**：面向人的文档、回复、代码注释与提交信息统一由主控在验真后编写，做到直白、准确、可对照源码核验；尚无法实测验证的推断按全局证据规范标明置信度与依据。
