---
name: codex-commander
description: >-
  Global orchestration runbook for delegating bounded complex implementation,
  refactoring, complex tests, deep root-cause debugging, architecture critique,
  and independent cross-model reviews to the local `codex` CLI while keeping
  direction, verification, human-facing prose, and Git commit/release authority
  strictly in the primary agent. Activate whenever preparing, running, resuming,
  or reviewing a local Codex delegation across any repository.
---

# 主控调度 Codex 全局协作规程（`codex-commander`）

这套跨项目双代理协作把职责清晰一分为二：**主控掌方向、门禁与对外表达，Codex 专攻边界清晰的代码攻坚与跨模型独立审查**。

具体分工依据两者的实际能力边界：本地 `codex` CLI（命令行工具）适合在明确范围内完成跨文件复杂实现、深度故障排查与异构代码审计，补足单模型视角的盲区；主控代理负责锁定问题方向、把控仓库 Hook（生命周期钩子）与授权边界、执行最终验证与提交，并统一编写面向人的清晰文档。

---

## 1. 协作场景与参数映射

执行具体任务时，主控按任务类型向同级脚本 [codex_run.py](./scripts/codex_run.py) 传入对应的沙盒（`--sandbox`）与推理深度（`--effort`）参数：

| 协作场景 | 传入 `codex_run.py run` 的核心参数 | 产出与后续动作 |
| --- | --- | --- |
| **边界已锁定的复杂实现、多文件重构、复杂单测** | `--sandbox workspace-write --effort high` | 在目标工作区留下未提交改动与四段式说明；主控审 `git diff` 并跑测试验收，需纠偏时用 `resume` |
| **并行两路互不重叠开发（副手隔离写入）** | `--sandbox workspace-write --effort high --worktree` | 仅用于 Git 仓库持久会话；Codex 在独立 Git 工作树写入，主控按返回的 `worktree_path` 审 diff、合并并清理工作树 |
| **疑难根因排查、架构方案挑刺、发布前独立审查** | `--sandbox read-only --ephemeral --effort xhigh` | 只读且无持久化会话（`--ephemeral`），零上下文污染；产出源码/实测证据与分级问题 5 列表 |

> **环境不可用时的回退**：派单前先运行 `check` 自检。若本机未安装 `codex`、鉴权失效、配额耗尽或执行超时，将审查与排障任务平滑转交全新的只读 `research` 子代理，开发任务改由主控亲自完成，并在回复中说明回退原因。

---

## 2. 派单四原则

### 原则一：先收口目标再派单
- **怎么做**：派单前由主控先锁定唯一主要矛盾、核心接口或数据结构以及本地验收命令，再把清晰边界写入任务单。
- **原因**：范围越具体，Codex 越能把推理算力集中在关键问题上，减少开放式试探。

### 原则二：白名单划定改动范围，透传当前项目约束
- **怎么做**：开发单精确列出允许修改的文件或目录清单，同时把当前仓库 `AGENTS.md` 中的专属规则（如分支/目录隔离、只读外部资产、测试命令）写入任务单；范围外顺带发现的问题只附证据记录在回报里，交由主控另行排期处理。
- **原因**：使本轮代码变更与当前授权范围严格对齐，也让本全局规程无需复制即可适配任意项目。

### 原则三：显式锁定最小沙盒，模型配置单一权威源，主控独占提交权
- **怎么做**：
  - 每次调用都显式传入 `--sandbox` 与 `--effort`，把权限与推理深度锁定在当前任务所需范围；
  - 模型默认直接继承 `~/.codex/config.toml` 配置，仅当用户或项目明确指定模型时再通过 `--model` 或环境变量 `CODEX_MODEL` 覆盖；
  - 提交发布（`git commit` / `tag` / `push`）、不可逆数据操作，以及读取 `.env`、私钥等涉密文件，全部留在主控侧按用户授权执行，由主控隔离处理。
- **原因**：操作系统级沙盒提供硬权限边界，由主控统一验收并提交能确保项目测试与仓库 Hook 完整生效。

### 原则四：遇歧义即停损，返工限一轮收敛，审查只提供客观事实
- **怎么做**：
  - 在任务单中约定停损条件：遇需求歧义、隐含跨边界依赖或复杂度远超预期时，立即带证据停手交主控裁决；
  - 同一开发单按「**1 轮首做 + 最多 1 轮 `resume` 定向纠偏**」推进（主控核对返回 JSON 中的 `rounds` 字段）；两轮仍未收敛时由主控接管或重新拆解；
  - 审查与排障任务单只放入客观事实材料（改动清单、文件路径、报错、日志与待核验焦点），让 Codex 基于一手证据独立下结论，把主控的初步判断留在单外以免诱导迎合。
- **原因**：把试错成本控制在可控轮次内，并确保跨模型审查结论保持独立。

---

## 3. 暂存目录与任务单骨架

将任务单、事件日志（JSONL，按行分隔的 JSON）、会话元数据与报告全部放在当前会话私有暂存目录 `<scratch>/codex/<task_id>/`（例如 `<appDataDir>/brain/<conversation-id>/scratch/codex/<task_id>/`），使目标项目仓库始终保持零额外文件。

### 任务单骨架（写入 `<scratch>/codex/<task_id>/brief.md`）

```markdown
- 目标与接口：<本单唯一交付目标、核心签名或需核验的业务焦点>
- 允许改动范围与项目约束：<精确文件/目录白名单，或“只读审查”；附当前项目的目录隔离/只读资产约束。范围外发现仅附证据写入回报，交主控处理>
- 客观事实与验真：<需满足的不变量与本地验收命令；审查/排障单附日志、报错与核验焦点等纯事实材料>
- 停损与回报：<遇歧义或超范围立即带证据停手回报；按约定格式交付，面向人的文档更新与 Git 提交留待主控验收后完成>
```

---

## 4. 脚本调用、产出与失败处置

使用同级纯 Python 3 标准库脚本 [codex_run.py](./scripts/codex_run.py)（路径为本 `SKILL.md` 所在目录下的 `scripts/codex_run.py`）执行调度。该脚本只做机械 CLI 适配：显式传递沙盒与推理参数、识别 Git 三态（`git` / `not_git` / `error`）、分离 stdout JSONL 与 stderr 日志、清理超时进程组、提取 `thread_id` 与 `worktree_path`，并将结果以结构化 JSON 输出到 stdout。

### 标准命令

```bash
SCRIPT="<本 SKILL.md 所在目录>/scripts/codex_run.py"
OUT="<scratch>/codex/<task_id>"

# 1. 环境与仓库自检
python3 "$SCRIPT" check --cwd .

# 2. 开发 / 重构 / 复杂单测（每次 run 使用独立新目录，允许先在其中写好 brief.md）
python3 "$SCRIPT" run --cwd . --out-dir "$OUT" \
  --sandbox workspace-write --effort high --brief "$OUT/brief.md"

#    并行两路互不重叠开发时，为副手换新目录并追加 --worktree（仅 Git 仓库可用）：
python3 "$SCRIPT" run --cwd . --out-dir "${OUT}_wt" \
  --sandbox workspace-write --effort high --worktree --brief "${OUT}_wt/brief.md"

# 3. 开发单定向纠偏（默认沿用 $OUT/meta.json 的 thread_id、sandbox 与原目录，按原则四限 1 轮）
python3 "$SCRIPT" resume --out-dir "$OUT" \
  --prompt "主控复核发现以下具体问题，请仅修正这几处并保持其余不变：..."

#    如需调整沙盒，或在全新目录按 thread_id 独立续聊，显式传入 --sandbox（及 --cwd / --thread-id）：
python3 "$SCRIPT" resume --out-dir "${OUT}_ext" --sandbox read-only --cwd . --thread-id "<tid>" \
  --prompt "..."

# 4. 根因深挖 / 架构挑刺 / 独立代码与业务审查（只读无状态 + xhigh）
python3 "$SCRIPT" run --cwd . --out-dir "${OUT}_audit" \
  --sandbox read-only --ephemeral --effort xhigh --brief "${OUT}_audit/brief.md"
```

- **通用可选参数**：`--model <name>`（或环境变量 `CODEX_MODEL`）覆写默认模型；`--effort low|medium|high|xhigh` 设置推理深度；`--timeout <sec>` 设置非负超时秒数（默认 `900`，`0` 表示不限）；`--prompt "<文本>"` 可替代 `--brief <文件>`。
- **并发约束**：同一工作区同一时刻保持单写；只读无状态审查可与主控巡检自由并行。

### 产出说明与失败续接点

| 子命令 | 正常产出（stdout JSON 关键字段 + 落盘文件） | 失败时停在哪里、如何继续 |
| --- | --- | --- |
| `check` | `ok`、`available`、`version`、`git_status`（`git`/`not_git`/`error`）、`worktree_supported`、`model_source` | `ok: false`（退出码 `2`）表示未安装或执行失败，按 §1 回退至 `research` 子代理或主控直做 |
| `run` | `ok`、`rounds`、`thread_id`、`worktree_status` / `worktree_path`、`report_path`、`report_source`、`errors`；落盘 `brief.md`、`events.jsonl`、`stderr.log`、`report.md`、`meta.json`（持久会话另写 `thread_id.txt`） | ① 参数/目录占用/目录锁/Git 探测异常直接以退出码 `2` 终止，按 `error` 修复或换新 `--out-dir` 后重跑；② 超时返回退出码 `124`（已清理整个进程组），先查 `stderr.log` 与 `events.jsonl`，缩小范围或调高 `--timeout` 后用新目录重跑；③ `--worktree` 结束后若 `worktree_status` 非 `detected`（如 `ambiguous` 或 `enum_failed`），先结合 `worktree_paths` 与 `git worktree list` 人工核对归属再操作 |
| `resume` | `ok`、`attempt`、`rounds`、`sandbox`、`thread_id`、`report_path`、`errors`；每次尝试独立落盘 `prompt_a<N>.md`、`events_a<N>.jsonl`、`stderr_a<N>.log`、`report_a<N>.md` 并原子更新 `meta.json` | 失败时不覆盖 `meta.json` 中原先已确认的 `thread_id`、`cwd` 与 `sandbox`，仅记录本次 `last_*` 诊断字段；查对应 `stderr_a<N>.log` 排除环境错误后可重试，若属方案/边界偏差且已达 1 轮上限，由主控接管或重新拆单 |

---

## 5. 回报格式与主控验收收口

1. **约定结构化纯事实回报**：
   - **开发单**固定回报四段：`改动清单与摘要` / `关键取舍与边界` / `实跑验证结果` / `范围外发现与遗留风险`。
   - **审查与排障单**默认回报通用 5 列表：
     `| 级别 (P0/P1/P2) | 文件与行号 | 证据与问题 | 具体修法 | 建议时机 |`
     （若所在项目定义了专属分级口径，如四象限 `Q1–Q4`，在任务单中直接指定按项目口径回报）。
2. **主控亲验后再拍板**：收到开发单后必审 `git diff`（使用 `--worktree` 时核查 `worktree_path`，非 Git 目录核查修改文件清单）并亲跑项目验证；收到审查单后逐条对照源码或实测核实真伪，按全局最优拍板取舍。
3. **主控统一完成面向人的文字收口**：项目文档、回复、代码注释与提交信息统一由主控在验真后落盘，改写为直白、明确、以证据为依据的中文结论；尚无法验证的推断按当前会话的全局写作与证据规范明确标出依据与不确定性。
