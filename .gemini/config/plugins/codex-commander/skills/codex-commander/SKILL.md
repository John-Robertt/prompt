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

本规程定义主控代理与本地 `codex` CLI（命令行工具）的跨项目分工、派单原则、脚本调用、异常续接与验收流程。两者按职责配合：**主控负责锁定目标、切分范围、判断优先级、决定推进节奏、撰写面向人内容并执行 Git 提交；Codex 负责在锁定边界内完成多文件代码落地，或以只读独立视角产出可复现的事实证据。**

---

## 1. 协作场景与参数映射

主控通过同级脚本 [codex_run.py](./scripts/codex_run.py) 调用 `codex`，按任务目标选择权限沙盒（`--sandbox`）与推理深度（`--effort`）。每次 `run` 都会创建全新独立会话，自动保存会话编号（`thread_id`）与完整事件日志，确保结果可复核、超时或中断后可接续：

| 协作场景 | 传入 `codex_run.py run` 的核心参数 | 产出与主控后续动作 |
| --- | --- | --- |
| **边界已锁定的复杂实现、多文件重构、复杂单元测试** | `--sandbox workspace-write --effort high` | 在目标工作区产出未提交改动与四段式报告；主控审阅 `git diff` 并运行测试验收，需要局部纠偏时执行 `resume` |
| **两路互不重叠的并行开发** | `--sandbox workspace-write --effort high --worktree` | 适用于 Git 仓库；Codex 在独立 Git 工作树（`worktree`）中修改，主控核查返回的 `worktree_path` 差异、合并并清理工作树 |
| **疑难根因排查、架构评审、发布前独立证据审查** | `--sandbox read-only --effort xhigh` | 启动全新只读会话并持久化 `thread_id`；产出带触发前提标签的客观证据与建议级别，由主控核实并定级 |

> 遇环境不可用或单次执行超时（退出码 `124`）时，统一按 [§4.3 异常诊断与续接流程](#43-异常诊断与续接流程) 先查现场再分流。

---

## 2. 派单四原则

### 原则一：锁定单一焦点，按内聚子域切分任务
- **做法**：派单前明确本单唯一交付目标、核心接口或数据结构及本地验收命令。面对跨多模块的大型仓库审查，按高内聚子域拆分成单次可独立完成的任务单（通常 1–3 个关联模块）。
- **原因**：让推理算力集中在当前主要矛盾上，产出更精准，同时让单次执行时长可控。

### 原则二：用白名单划定边界，透传仓库约束
- **做法**：开发单逐项列出允许修改的文件或目录清单，并透传当前仓库 `AGENTS.md` 中的专属约束（如目录隔离、只读外部资产、验收命令）。Codex 在范围外发现的问题只附证据写入回报，交由主控另行安排。
- **原因**：让改动范围与授权范围严格一致，同时保证本规程可直接复用于任意仓库。

### 原则三：显式锁定最小权限，决策与提交归主控
- **做法**：每次调用都显式传入 `--sandbox` 与 `--effort`；模型默认继承 `~/.codex/config.toml`，需要覆写时再传 `--model` 或设置 `CODEX_MODEL`。方向取舍、问题最终定级、阶段放行、面向人文档撰写，以及 `git commit / tag / push`、不可逆数据操作和密钥处理，全部由主控完成。
- **原因**：操作系统级沙盒提供硬权限边界，由主控统筹判断与提交可确保全局目标优先于局部优化。

### 原则四：明确收敛轮次，开发遇歧义即停，审查只交客观事实
- **轮次口径**：`rounds` 仅统计成功完成并产出最终结论的轮次（`turn_completed: true`）；因超时中断而对同一会话执行 `resume` 属于当前轮续跑，不计入返工轮次。
- **开发单收敛边界**：遇到需求歧义、隐含跨边界依赖或真实约束冲突时，Codex 立即带证据停手回报主控裁决。同一开发单按「**1 轮首做 + 至多 1 轮 `resume` 定向纠偏**」执行；两轮后仍未收敛时，由主控接管或重新拆单。
- **审查单收敛边界**：同一阶段的独立证据审查默认执行 **1 轮**；主控筛选并修完确认的阻断项、跑通回归测试与对应反例后直接推进。仅当修复改动了核心公共契约或高风险架构路径时，主控追加 **至多 1 次严格限定于本次 `git diff` 差异的定点复核**，复核后由主控拍板。
- **审查单输入要求**：审查任务单只放改动范围、文件路径、报错日志与待核验焦点等纯事实材料，让 Codex 独立形成判断并输出可复现证据、触发前提与建议级别。

---

## 3. 暂存目录与任务单骨架

任务单、事件日志（`events.jsonl`，按行分隔的 JSON 事件流）、会话元数据与报告统一保存在当前会话私有暂存目录 `<scratch>/codex/<task_id>/`（例如 `<appDataDir>/brain/<conversation-id>/scratch/codex/<task_id>/`），保持目标项目仓库干净。

### 任务单骨架（写入 `<scratch>/codex/<task_id>/brief.md`）

```markdown
- 目标与接口：<本单唯一交付目标、核心签名或待核验的业务焦点>
- 允许改动范围与项目约束：<精确文件/目录白名单，或“只读证据审查”；附当前仓库的目录隔离与只读资产约束。范围外发现附证据写入回报>
- 客观事实与验真：<需满足的不变量与本地验收命令；审查/排障单附改动范围、日志、报错与核验焦点等纯事实材料>
- 停损与回报：<遇歧义或超范围立即带证据停手回报；审查单每条发现须在证据前标注触发前提（[正常路径可达] / [外部输入可达] / [人工篡改构造]）与建议级别，由主控核实定级；面向人文档更新与 Git 提交留待主控验收后完成>
```

---

## 4. 脚本调用、产出与异常续接

同级纯 Python 3 标准库脚本 [codex_run.py](./scripts/codex_run.py) 负责调用封装：显式透传沙盒与推理参数、探测 Git 状态（`git` / `not_git` / `error`）、分离标准输出事件流与标准错误日志、清理超时进程组、提取 `thread_id`、`worktree_path` 与现场进度诊断，并在标准输出打印结构化 JSON 结果。

### 4.1 标准命令

```bash
SCRIPT="<本 SKILL.md 所在目录>/scripts/codex_run.py"
OUT="<scratch>/codex/<task_id>"

# 1. 环境与仓库自检（派单前执行）
python3 "$SCRIPT" check --cwd .

# 2. 开发 / 重构 / 复杂单元测试（每次 run 使用独立新目录，可预先写入 brief.md）
python3 "$SCRIPT" run --cwd . --out-dir "$OUT" \
  --sandbox workspace-write --effort high --brief "$OUT/brief.md"

#    两路互不重叠并行开发时，换新目录并追加 --worktree（适用于 Git 仓库）：
python3 "$SCRIPT" run --cwd . --out-dir "${OUT}_wt" \
  --sandbox workspace-write --effort high --worktree --brief "${OUT}_wt/brief.md"

# 3. 独立根因排查 / 架构评审 / 代码与业务证据审查（全新只读会话 + 持久化 thread_id）
python3 "$SCRIPT" run --cwd . --out-dir "${OUT}_audit" \
  --sandbox read-only --effort xhigh --brief "${OUT}_audit/brief.md"

# 4. 续跑超时会话或执行定向纠偏（自动读取 $OUT/meta.json 的 thread_id、sandbox 与目录）
python3 "$SCRIPT" resume --out-dir "$OUT" \
  --prompt "上一轮因超时中断，请基于已有核查进展继续完成剩余步骤并输出最终报告。"

#    需要切换沙盒或在全新目录按指定 thread_id 续跑时，显式传入 --sandbox、--cwd 与 --thread-id：
python3 "$SCRIPT" resume --out-dir "${OUT}_ext" --sandbox read-only --cwd . --thread-id "<tid>" \
  --prompt "..."
```

- **可选参数**：`--model <name>`（或 `CODEX_MODEL`）覆写默认模型；`--effort low|medium|high|xhigh` 设置推理深度；`--timeout <sec>` 设置非负超时秒数（默认 `900`，`0` 表示不限）；`--prompt "<文本>"` 替代 `--brief <文件>`。
- **并发约束**：同一工作区同一时刻保持单写；只读审查可按互不重叠的子域并行，也可与主控本地检查并行。

### 4.2 正常产出

| 子命令 | 标准输出 JSON 关键字段 | 落盘文件 |
| --- | --- | --- |
| `check` | `ok`、`available`、`version`、`git_status`、`worktree_supported`、`model_source` | 无（只读探测） |
| `run` | `ok`、`rounds`、`thread_id`、`resumable`、`worktree_status` / `worktree_path`、`report_path`、`report_source`、`diagnostics`、`errors` | `brief.md`、`events.jsonl`、`stderr.log`、`report.md`、`thread_id.txt`、`meta.json` |
| `resume` | `ok`、`attempt`、`rounds`、`sandbox`、`thread_id`、`resumable`、`report_path`、`diagnostics`、`errors` | 按尝试独立落盘 `prompt_a<N>.md`、`events_a<N>.jsonl`、`stderr_a<N>.log`、`report_a<N>.md`，并原子更新 `meta.json`（失败时保留已确认的 `thread_id`、`cwd`、`sandbox`，追加 `last_*` 诊断字段） |

### 4.3 异常诊断与续接流程

遇到非零退出码时，按退出类型定位停点并选择对应续接动作：

1. **参数、目录或 Git 探测异常（退出码 `2`）**：
   - `check` 返回 `ok: false`：说明本机缺少 `codex` 或环境异常，转入下方第 4 条环境回退。
   - `run` / `resume` 返回退出码 `2`：表示参数错误、输出目录已占用、文件锁冲突或 Git 探测失败，按 `error` 修正参数或换用新的 `--out-dir` 后重跑。
2. **单次执行超时（退出码 `124`，脚本已清理进程组并持久化 `thread_id`）**：
   先读取返回 JSON 中的 `resumable` 与 `diagnostics`（`event_count`、`completed_commands`、`pending_commands`、`last_event_type`、`last_agent_message_preview`、`idle_since_last_event_sec`），并结合 `events.jsonl` 尾部与 `stderr.log` 判断真实进展与超时原因，再按三类现场分流：
   - **正常推进但时间未够**（`resumable: true`、已稳定推进多步且 `pending_commands` 为空或正执行合理收尾）→ 直接执行 `codex_run.py resume --out-dir "$OUT"` 续跑完成（按需调高 `--timeout`），保留全部已有分析上下文。
   - **卡在单条慢命令或误入循环**（`resumable: true` 且 `pending_commands` 长期无输出，或日志显示反复试错）→ 先查明该命令或报错原因，再通过 `resume` 明确要求跳过或替换为指定方案后继续完成。
   - **单会话体量过大、或上游网络/配额挂死** → 确认 `resume` 无法推进后，按需缩小范围拆单重跑，或转入下方第 4 条环境回退，并在向用户的回复中写明实测原因。
3. **工作树归属异常（`--worktree` 结束且 `worktree_status` 非 `detected`）**：
   对照返回 JSON 中的 `worktree_paths` 与 `git worktree list` 确认实际目录归属后再合并或清理。
4. **环境不可用或会话无法续跑时的回退**：
   当确认本机未安装 `codex`、鉴权失效、配额耗尽、命中上游内容风控，或排查后确认会话不可恢复时，将审查与排障任务改按纯接口/状态机视角拆分或交全新只读 `research` 子代理完成，将开发任务由主控直接完成，并在回复中说明实测原因。

---

## 5. 回报格式与主控验收分流

1. **结构化纯事实回报**：
   - **开发单**固定回报四段：`改动清单与摘要` / `关键取舍与边界` / `实跑验证结果` / `范围外发现与遗留风险`。
   - **审查与排障单**回报 5 列表：
     `| 建议级别 (P0/P1/P2) | 文件与行号 | [触发前提] 证据与问题 | 具体修法 | 建议时机 |`
     项目另有专属分级口径（如四象限 `Q1–Q4`）时，在任务单中指定为“建议象限”。每条发现的「证据与问题」首处标明触发前提：
     - **`[正常路径可达]`**：正常调用与真实使用流程即可触发；
     - **`[外部输入可达]`**：外部文件、网络消息或命令行参数传入即可触发；
     - **`[人工篡改构造]`**：需手动修改内部序列化快照、受控报告或私有状态才可构造。
2. **主控亲验并独立完成三级分流**：
   - 收到开发回报后，主控审阅 `git diff`（使用 `--worktree` 时核查 `worktree_path`）并亲自运行验收命令。
   - 收到审查回报后，主控逐条对照源码或实测核实真伪，按全局目标与真实影响面决定最终归属：
     - **当轮修复（阻断项）**：当前交付目标下属于 `[正常路径可达]` 或 `[外部输入可达]`，且引发真实正确性错误、安全风险、数据损坏或已有契约回归的问题；
     - **归档延后（待修清单）**：`[人工篡改构造]` 类对抗边界、与本轮目标无关的历史局限，或改动成本高于当前收益的局部加固；
     - **直接舍弃**：缺乏真实影响面的过度防御或纯风格偏好。
   - 定点复核仅核验本轮修复是否闭环且无新回归，保持既定分级口径稳定；主控验收完成后即拍板进入下一阶段。
3. **主控统一完成对外表达**：面向人的文档、回复、代码注释与提交信息统一由主控在验真后编写，做到直白、准确、可对照源码核验；尚无法实测验证的推断按全局证据规范标明置信度与依据。
