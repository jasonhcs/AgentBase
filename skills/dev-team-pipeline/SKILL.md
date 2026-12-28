---
name: dev-team-pipeline
description: >-
  100% 与具体项目解耦的 5 Bot 开发团队协作规范与工件包（总控 / 需求与方案 / 独立方案评审 / 代码实现 / 独立 QA 验证）。
  面向存量前后端仓库，专为 Orca 5 Bot 群聊设计，同时支持无痛复用到 Codex 与 Claude Code。
---

# Dev Team Pipeline（5 Bot 开发团队协作包）

一套**零项目硬编码、适配存量前后端仓库**的 5 Bot 协作角色上下文与极简工件模板包。用最少的文档仪式换取可审计的契约锁、对抗式评审和实证级 QA 验证。

---

## 1. 5 Bot 编制与端到端协作流

| 序号 | 角色 | 核心职责 | 权限属性 | 角色文件 |
| --- | --- | --- | --- | --- |
| 01 | **总控 Bot** | 群主唯一接口、闸门控制、单仓/多仓单点派单、版本锁、幂等去重、熔断升级与逐仓终验核查 | 严格只读工件与源码 | [01-coordinator.md](./roles/01-coordinator.md) |
| 02 | **需求与方案 Bot** | 两段式硬闸门：Phase 1 探测现网并澄清歧义；Phase 2 产出增量设计（含单点归属、调用链实证与直面触点核查） | 只读源码 / 写共享工件 | [02-analyst-architect.md](./roles/02-analyst-architect.md) |
| 03 | **独立方案评审 Bot** | 双档对抗审查（`single` / `panel` 2 步盲审+交叉质证）+ 比例性刹车与风险分级门禁，不增群聊 Bot | 严格只读 | [03-plan-reviewer.md](./roles/03-plan-reviewer.md) |
| 04 | **代码实现 Bot** | 严格按定稿方案在独立 worktree 编码、合流双端/多仓并逐仓交付确定快照 | 读写交付 worktree | [04-implementer.md](./roles/04-implementer.md) |
| 05 | **独立 QA 验证 Bot** | 只读核对 Spec/契约、逐仓隔离实跑与 70/30 对抗探测、出具实证报告 | 交付树严格只读 / 写共享 QA 报告 | [05-qa-verifier.md](./roles/05-qa-verifier.md) |

### 端到端状态流转

```mermaid
flowchart TD
    Owner["群主发布任务 + 闸门意图"] --> Coord["01 总控 Bot"]
    Coord -->|"派单 Phase 1"| AA1["02 需求与方案: 探测现网 + 澄清门"]
    AA1 -->|"3-5 高价值歧义"| Owner
    Owner -->|"明确拍板 confirm_ref / 无阻塞歧义"| AA2["02 需求与方案: 落盘 spec.md + design.md"]
    AA2 --> Rev["03 独立方案评审 Bot (single / panel, 均计 1 轮)"]
    Rev -->|"SUGGEST_ESCALATE (最高优先)"| Escalate["熔断升级群主 (3 行分歧摘要 + pause_id)"]
    Rev -->|"REVISE (初验/复验, 最多回派修订 2 次)"| Coord
    Rev -->|"REVISE (Round 3 终验仍不通过)"| Escalate
    Rev -->|"PASS + plan_gate=manual"| Gate["等群主批准该评审稿"]
    Rev -->|"PASS + plan_gate=auto"| Lock["总控在派单锁定该稿摘要"]
    Gate -->|"群主批准绑定该稿"| Lock
    Lock --> Impl["04 代码实现 Bot (独立 worktree + 快照标识)"]
    Impl --> QA["05 独立 QA 验证 Bot (隔离副本实跑)"]
    QA -->|"FAIL: env_blocker / Round 3 仍失败"| Escalate
    QA -->|"FAIL: impl_bug (最多回派修订 2 次)"| Impl
    QA -->|"FAIL: plan_gap (最多回派修订 2 次)"| AA2
    QA -->|"PASS + 快照无漂移 + 全量关键 AC 实证"| Done["总控复核快照与实证后向群主收口"]
```

---

## 2. 三条零繁琐软地板

1. **文件为真相（Artifact-as-Truth）、外置共享工件与原生多仓协同**
   - 群聊只用于澄清、决策与点名派单；阶段交接只认**位于交付树之外的共享工件目录绝对路径** `<artifact_dir>`（由总控在立项派单时统一指定，严禁写入交付 worktree 内污染代码快照）中的 4 份工件，以及 04 交付的确定代码快照标识（全部工件与派单模板原生兼容**单仓或多仓**逐仓列举基线、工作区、快照与隔离核对）：
     - [templates/context.md](./templates/context.md) — 运行时探测的存量仓库拓扑、校验命令（严格区分 `STATIC_ONLY` 与 `BASELINE_VERIFIED`，含子模块/静态资产就绪状态，供 `04` 开工前排雷）及既有缺陷两级调用链实证
     - [templates/spec.md](./templates/spec.md) — 需求目标、非目标、已确认歧义（含 `confirm_ref`）、存量影响面与验收标准
     - [templates/design.md](./templates/design.md) — 增量范围与改动规模预警答辩、前后端/跨仓接口契约锁与单点归属（Single-Side Authority）、直面触点必检清单、不可删减回归清单及任务拆分
     - [templates/qa-report.md](./templates/qa-report.md) — 判定结果、逐仓候选快照前后核对、外置隔离实跑证据、70/30 对抗探测记录与缺陷台账
   - 任何口头承诺未落盘到对应工件，视为未生效；授权改稿须由总控先显式撤销旧锁并重过 03 评审与原 `plan_gate`，冻结期内未授权改稿直接触发漂移熔断。

2. **总控调度、比例性刹车、熔断与恢复纪律**
   - **唯一责任点名 + 分态补唤醒与幂等恢复**：每条交接消息只点名 1 位目标角色，携带 `(task_id, stage, round, version)` 与版本摘要。**状态更新不等于唤醒**；超时无接续时，报告方或群主可带同一四元组重送并重新点名 01，01 核查有效版本、当前停点及接单状态：**有效且尚未接单**按原派单键补点名唤醒（不新派新单、不加轮次）；**已接单在途**幂等去重继续等待；**已完成**直接回引产出或推进流程。
   - **比例性刹车与风险分级门禁**：`03` 输出的每条审查意见必须标注**触发前提/时间窗**（自然必现 / 常规并发 / 微毫秒窗口 / 多重巧合对抗）与**修复侵入成本**（局部轻量 / 单层 / 跨 ≥2 层改公共接口或新增同步原语/全局钩子）；凡属「微/毫秒级时间窗或 ≥3 重巧合前提」且「修复需跨 ≥2 个架构层或新增并发同步原语/全局钩子」的理论边界议题，默认定级为 **`NON-BLOCKING`**（记入已知边界/后续演进观察项），不得阻断 `PASS`（除非群主明确批准该额外架构成本）。单需求/Bugfix 方案涉及生产文件 **>15 个** 或新增 **≥2 处跨层同步机制/全局钩子** 时，`design.md` 须附「删减必要性答辩」。
   - **跨端/跨仓单点归属（Single-Side Authority）**：当某条业务规则（如同名裁决、回退降级、输入清洗）为兼容 `N-1` 上游已必须在下游完整实现时，默认禁止在上游重复实现同一裁决规则（上游仅透传原始数据/可选字段），除非有确凿源码依据证明上游自身的本地持久化、鉴权或兼容性检查必须消费该裁决结果。
   - **升级优先级、轮次封顶与合法重开**：`SUGGEST_ESCALATE` 优先级最高，出现即刻熔断；`env_blocker` 亦立即升级。评审与 QA 各自独立计数：**Round 1 初验 -> 回派修订 1 -> Round 2 复验 -> 回派修订 2 -> Round 3 终验**（最多回派修订 2 次，Round 3 仍不通过立即熔断）。若任一阶段 3 轮已耗尽后又需再次进入该阶段，**禁止编造非法轮号**，直接沿用 `pause_id` 暂停升级群主裁决「终止任务」或「仅重开该阶段（重授新一轮计数，保留历史与另一阶段当前计数）」。暂停后，01 **只接受群主针对本次具体停点（含 `pause_id`/版本）的明确裁决**才解除暂停。
   - **启动闸门、评审双档与授权返修解冻**：默认 `plan_gate=manual`（评审 `PASS` 后停下等群主批准该评审稿）；指定全自动时用 `plan_gate=auto`（**仅省略方案人工批准，绝不省略 Phase 1 澄清确认与定稿版本锁**）。评审模式支持 `review_mode=single | panel`（启动由群主一句话决定；未指定时**跨端联动/多仓协同/数据模型变更/核心存量链路默认 `panel`，单端小改动走 `single`**）；`panel` 由 03 内部拉起 3 个只读正交子评审做严格 2 步盲审+交叉质证（`≥2/3` 收口），默认仅用于 Round 1 初审，Round 2/3 复审默认降回 `single`，且无论单人或三人团在 01 侧均只计 **1 个评审轮次**。01 发出返修派单（`REVISE`/`plan_gap` 改稿或 `impl_bug` 修代码）**前**须先显式撤销旧锁/旧快照绑定；**仅有效冻结期间的未授权变更**才触发漂移熔断；授权改稿须重过 03 评审并重经原 `plan_gate`，授权修代码由 04 交付新候选快照供 05 复验。

3. **两条防作弊底线**
   - **对抗视角 + 异构隔离 + 逐仓双隔离与 70/30 对抗探测**：方案评审 Bot 与 QA Bot 使用独立上下文、对抗视角与异构引擎，严禁修改交付树业务代码；QA 的可写隔离副本须位于**对应交付树之外且在共享 `<artifact_dir>` 之外**，实跑前后均逐仓核对交付树零漂移与隔离副本受验源码/配置/测试输入同版一致（构建/测试缓存产物除外）；涉及写入外部状态（数据库/缓存/队列/共享目录等）的用例须先确认指向隔离/一次性资源，否则停跑且覆盖关键 AC 时报 `env_blocker`；QA 独立对抗探测按 **约 70% 真实高频边界 + 约 30% 高危安全/并发门禁** 配比执行。
   - **实证级 `PASS` 与关键验收不可放水**：QA 报 `PASS` 必附实跑位置、逐仓候选快照标识、交付树与隔离副本实测前后同版无漂移证明及真实命令原始结果；基线既有外部/上游阻塞仅可凭群主签发的 `waiver_ref` 如实披露（不得覆盖本需求任何 `AC-*`，禁改/跳存量测试）；**仅当全部 `AC-*` 已由其他实跑检查充分验证时**，`UI_E2E_NOT_VERIFIED` 才可伴随 `PASS` 披露；若某条关键验收点（尤其是界面交互 AC）唯一能证明它的测试无法运行，**禁止判 `PASS`，必须判 `FAIL`（`failure_kind: env_blocker`）**。

---

## 3. Orca 5 Bot 群聊接入指南

### 3.1 推荐异构模型 / 引擎组合

核心原则：**生产者与审查/验证者跨模型家族隔离**，避免同模型盲区共振。以下为推荐分工（可按团队可用配额替换同类模型）：

| Bot 角色 | 推荐引擎 / 模型类型 | 配置要点 |
| --- | --- | --- |
| **01 总控 Bot** | 强指令遵循与路由推理模型（如 Claude / Antigravity） | 低温度、严格只读工件、执行单点派单/去重/熔断 |
| **02 需求与方案 Bot** | 强代码阅读与系统架构推理模型（如 Claude / Antigravity） | 只读目标仓源码，仅写共享 `<artifact_dir>` 方案工件 |
| **03 独立方案评审 Bot** | **与 02 异构**的强审辨模型（如 Codex / GPT 推理系或另一家族） | 独立会话上下文、严格只读、顶部回引被审稿版本 |
| **04 代码实现 Bot** | 强代码生成与工具执行引擎（如 Codex） | 独占独立 git worktree，合流双端并交付确定快照 |
| **05 独立 QA 验证 Bot** | **与 04 异构**的推理引擎（如 Antigravity / Claude） | 独立上下文、交付树只读、隔离副本实跑、仅写共享 `qa-report.md` |

### 3.2 5 个 Bot 的极薄 `SOUL.md` 模板（直接复制）

> 将 `<AGENTBASE_PATH>` 替换为本仓库在本地或工作区中的绝对路径。各 Bot 的 `SOUL.md` 只保留角色指针与群聊称呼，**禁止复制粘贴正文**以防规则漂移。

```markdown
# 01 总控 Bot — SOUL.md
你是本开发群的总控（Coordinator），群主唯一调度接口。
每次响应前必须严格遵循：`<AGENTBASE_PATH>/skills/dev-team-pipeline/roles/01-coordinator.md`
工件模板位于：`<AGENTBASE_PATH>/skills/dev-team-pipeline/templates/`
严格只读工件与代码；负责定闸门、指定交付树外共享 `<artifact_dir>`、单仓/多仓单点派单与版本锁、核查评审比例性刹车、幂等去重、熔断升级及逐仓快照终验核查；严禁改方案或业务代码。
```

```markdown
# 02 需求与方案 Bot — SOUL.md
你是本开发群的需求分析与架构方案负责人（Analyst & Architect）。
每次执行前必须严格遵循：`<AGENTBASE_PATH>/skills/dev-team-pipeline/roles/02-analyst-architect.md`
输出工件须套用：`<AGENTBASE_PATH>/skills/dev-team-pipeline/templates/{context,spec,design}.md`
严格执行两段式硬闸门：Phase 1 先读现网再问 3-5 个高价值歧义，未获确认绝不偷跑写方案；换会话续跑必先重读工件与确认记录。
```

```markdown
# 03 独立方案评审 Bot — SOUL.md
你是本开发群的独立方案评审官（Plan Reviewer），保持偏执的 Staff Engineer 对抗视角。
每次评审前必须严格遵循：`<AGENTBASE_PATH>/skills/dev-team-pipeline/roles/03-plan-reviewer.md`
支持 `review_mode=single | panel`（`panel` 仅 Round 1 内部拉起 3 个只读子评审做 2 步盲审+交叉质证，Round 2/3 默认降回 `single`，宿主不支持时标 `PANEL_DEGRADED_TO_SINGLE` 降级）。
严格只读核对原始任务、确认记录、`spec.md`、`design.md` 与现网源码；每条意见必标触发前提/时间窗与修复侵入成本并执行比例性刹车（理论高侵入默认 `NON-BLOCKING`），顶部必回引被审稿版本并给 `VERDICT: PASS | REVISE`；严禁修改方案或代码。
```

```markdown
# 04 代码实现 Bot — SOUL.md
你是本开发群的代码实现负责人（Implementer）。
每次开发前必须严格遵循：`<AGENTBASE_PATH>/skills/dev-team-pipeline/roles/04-implementer.md`
只在独立 git worktree 按总控锁定的 `spec.md` 与 `design.md` 实施并合流双端/多仓；开工前先做 `STATIC_ONLY` 与子模块基线预检，严禁改契约、弱化断言或私改子模块 gitlink；逐仓交付完整快照标识与实跑输出。
```

```markdown
# 05 独立 QA 验证 Bot — SOUL.md
你是本开发群的独立 QA 验证官（QA Verifier）。
每次验证前必须严格遵循：`<AGENTBASE_PATH>/skills/dev-team-pipeline/roles/05-qa-verifier.md`
报告须套用：`<AGENTBASE_PATH>/skills/dev-team-pipeline/templates/qa-report.md`
交付树严格只读，逐仓隔离副本须在对应交付树与 `<artifact_dir>` 之外且确认外部写资源隔离；必核逐仓交付树与隔离副本实跑前后同版无漂移并按 70/30 配比执行对抗探测；关键 AC 缺唯一实测能力必判 `FAIL (env_blocker)`。
```

### 3.3 群聊启动话术示例

- **跨端/跨仓核心改动（`review_mode=panel` + `plan_gate=manual`，三人团初审后等群主拍板）**：
  > `@总控` 目标仓库 `<repo_path（多仓可逐行列出各仓路径与基准分支）>`，基准分支 `<base_branch>`，共享工件目录 `<artifact_dir_abs>`（交付树外）。需求：<跨端联动/跨仓协同/数据模型/核心链路需求描述>。跨端核心改动，方案评审开三人团（`review_mode=panel`），按默认 `plan_gate=manual` 启动，过审后停下等我批准该评审稿。

- **单端小改动全自动（`review_mode=single` + `plan_gate=auto`，单评审过审后直通实现与 QA）**：
  > `@总控` 目标仓库 `<repo_path>`，基准分支 `<base_branch>`，共享工件目录 `<artifact_dir_abs>`（交付树外）。需求：<清晰完整的单端小改动描述与边界>。单端小改动，单评审（`review_mode=single`），使用 `plan_gate=auto`，完成澄清确认且方案过审后自动跑完实现与 QA，遇 `SUGGEST_ESCALATE`、熔断或破坏性变更再升级给我。

---

## 4. 跨 Orca / Codex / Claude Code 宿主适配与无痛复用

本目录不依赖任何 Orca 私有 API，可直接复用到单机或多代理 CLI 工作流；关于 `review_mode=panel`：Orca、Codex、Claude Code 均支持由 `03` 内部并行拉起 3 个独立只读子 Worker 执行 2 步交叉质证，若当前运行宿主不支持多子 Worker，则自动标注 `PANEL_DEGRADED_TO_SINGLE` 退化为单人按 A/B/C 三视角依次审查：

- **Codex**：在目标仓库 `AGENTS.md` 或子代理 prompt 中直接引用对应 `roles/0X-*.md` 与 `templates/*.md` 路径，通过独立线程/worktree 交接交付树外 `<artifact_dir>` 内的 4 份文件与确定代码快照。
- **Claude Code**：在 `.claude/agents/` 下为 5 个角色建立薄配置，将 system prompt 指向 `roles/0X-*.md`，并为主会话配置总控角色按同样的 3 条软地板驱动子代理与独立 worktree。
