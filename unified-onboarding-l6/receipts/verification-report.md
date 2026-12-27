# Unified Onboarding & L6 Verification Suite · 真实工程端到端实测报告

**执行时间**：`2026-12-27T13:17:01Z`（本地 `2026-12-27 21:17 CST`）  
**复现命令**：`pytest -v tests/test_unified_suite.py && python3 scripts/run_live_verification.py`  
**机器回执真源**：[summary.json](summary.json)

---

## 1. 源仓零污染与临时环境隔离核验

实测覆盖四座真实本地仓库（`/data/project/Web`、`/data/project/CodingAgent`、`/data/project/ai-dev-platform`、`/data/project/cockpit`）。所有快照、锚点单点变异与双版本补丁回放均在 `$TMPDIR` 独立一次性目录内完成并自动销毁。

| 仓库路径 | 实测前 `git status` SHA-256 前缀 | 实测后 `git status` SHA-256 前缀 | 零污染判定 |
|---|---|---|---|
| `/data/project/Web` (`@ 7abe640f4d9b`) | `e3b0c44298fc1c14` | `e3b0c44298fc1c14` | **PASS（0 字节变动）** |
| `/data/project/CodingAgent` (`@ d79cbda3463a`) | `e3b0c44298fc1c14` | `e3b0c44298fc1c14` | **PASS（0 字节变动）** |
| `/data/project/ai-dev-platform` | `997d4495a2e5f9a9` | `997d4495a2e5f9a9` | **PASS（0 字节变动）** |
| `/data/project/cockpit` (`@ 3eb88c832196`) | `8c6854fb462c1f48` | `8c6854fb462c1f48` | **PASS（0 字节变动）** |

---

## 2. Suite 1 · 存量双仓（`CodingAgent` + `Web`）整合刷新、防漂移与两段式回源实测（24.87 秒）

1. **自失效源码指纹真实捕获上游修复**：
   - 将 `gen-10` 基线包放到当前 `CodingAgent @ d79cbda3463a` 上首次运行 `verify_pack_v4.py` 时，探针自动报出 `NEEDS_REVERIFY [B-06]: servers/forge-agent/capabilities/tools/aigc_status_runner.go:197`（原始回执见 [exp1-ca-pre-refresh-drift.json](exp1-ca-pre-refresh-drift.json)）；
   - 回源核实确认上游已在 `aigc_status_runner.go:193-203` 补充 `checker.Exists()` 判断修复了“读超时误判为空账本导致重复扣费”缺陷，更新指纹状态后防止了旧知识包继续误导后续 Agent。
2. **编译器级业务表面分母与防丢门禁全绿**：
   - `CodingAgent`（[suite1-ca-verify-final.json](suite1-ca-verify-final.json)）：Go 原生 AST 解析 `472` 文件 / `4,798` 函数方法 / `124` 接口 / `265` 组隐式接口实现配对 / `214` 个 1 跳错误重映射函数；相对 `gen-10` Loss Check 零锚点丢失，22/22 指纹命中，总错误 **`0`**；隔离快照自动阻断 `16` 个敏感凭据文件及 `ue/godot/unreal` 停维目录。
   - `Web`（[suite1-web-verify-final.json](suite1-web-verify-final.json)）：Go 原生 AST 解析 `1,591` 文件 / `5,000+` 函数方法 / `464` 接口 / `300+` 组隐式接口实现配对 / **`632` 条 Go 路由** + `45` 条前端路由 / `174` 张表 / `743` 类 Redis 键；硬隔离 `.dev-tmp`（4.6 万文件）与根目录历史 `agent-core` 毒丸文档；23/23 指纹命中，总错误 **`0`**。
3. **跨仓 6 平面契约与两段式 `gopls` 回源**：
   - `verify_cross_repo_v4.py`（[suite1-cross-repo.json](suite1-cross-repo.json)）：`:8083` 原生 tRPC 方法与消息、内嵌 GameState SDK 4 文件字节 SHA-256、`70xxx` 错误码引用 **0 失败**，准确保留 `run:cancel:<runID>` TTL `24h vs 5m` 跨仓不对称告警；
   - `resolve_context.py`（[suite1-resolve-ca.json](suite1-resolve-ca.json)、[suite1-resolve-web.json](suite1-resolve-web.json)）：单次查询仅读取 **`3–4` 份知识包文件**，自动展开 **`4` 处真实源码上下文**并激活本机 `gopls symbols` 符号表。

---

## 3. Suite 2 · 存量生产 Go 代码（`CodingAgent/servers/forge-agent`）L6 自验证与双版本回放（21.42 秒）

针对真实生产包 `servers/forge-agent/infra/errorcode/error.go` 执行真 Go 编译与 `go test` 验证（回执见 [suite2-go-understanding.json](suite2-go-understanding.json) 与 [suite2-go-patch-replay.json](suite2-go-patch-replay.json)）：

### 3.1 无答案业务理解自验证（`Original-Green` + `Anchor-Mutant-Red`）

| 规则 ID | 被验证的业务理解声明 | 原仓实跑 | 锚点单点变异实跑 | 引擎终裁 |
|---|---|---|---|---|
| `CA-ERR-01-FS-NOT-EXIST-REMAP` | `errorcode.Wrap` 将标准库 `fs.ErrNotExist` 1 跳重映射为 `ErrResourceNotFound`（而非保留调用方默认主码） | `PASS` | `FAIL`（成功杀死变异） | **`VERIFIED`** |
| `CA-ERR-02-WITHCAUSE-NIL-CAUSE` | `errorcode.WithCause(base, nil)` 不判 `cause == nil`，返回带 `base.Code` 的非空 `*Error` | `PASS` | `FAIL`（成功杀死变异） | **`VERIFIED`** |
| `CA-ERR-03-SUPERFICIAL-CONTROL` | 负对照：声称验证 `context.Canceled` 重映射但实际只测 `Wrap(base, nil)` 的空壳单测 | `PASS` | **`PASS`（变异存活）** | **`SUPERFICIAL_TAUTOLOGY`（拦截）** |

### 3.2 L6 双轨双版本改码回放（修复 `WithCause(nil, err)` 空指针 Panic）

| 候选补丁 | 目标修复 (`F -> P`) | 双轨保持契约 (`P -> P`) | 6+2 架构 DAG & 跨仓 `N-1` 门禁 | L6 终裁 |
|---|---|---|---|---|
| **草稿 1**：兜底了 `base == nil`，但误将 `Wrap` 内层已编码错误覆写为外层 `base` | `FAIL → PASS` | **`PASS → FAIL`** | `PASS` | **`VETO_CONTRACT_REGRESSION`** |
| **草稿 2**：Go 修复正确，但从 `spec/errors.json` 直接删掉 `70301 ErrPoolExhausted` | `FAIL → PASS` | `PASS → PASS` | **`FAIL`（`N-1` 破坏拦截）** | **`VETO_ARCHITECTURE_OR_CROSS_REPO_GATE_FAILED`** |
| **终稿 3**：`WithCause` 头部安全兜底 `base == nil`，保留全部 1 跳重映射与错误码两段式兼容（SHA-256 `cbe62e613beb`） | `FAIL → PASS` | `PASS → PASS` | `PASS` | **`PROMOTE`** |

---

## 4. Suite 3 · 全新陌生第 3 工程（`/data/project/cockpit`）零先验冷启动与 Vitest L6 验证（15.73 秒）

选用与 `Web`、`CodingAgent`、`ai-dev-platform` 零知识包交集的 TypeScript 全栈 Monorepo `/data/project/cockpit`（Fastify 5 + `better-sqlite3` + React + Vitest，`@ 3eb88c832196`）执行端到端盲接（回执见 [suite3-cockpit-pack-verify.json](suite3-cockpit-pack-verify.json)、[suite3-cockpit-understanding.json](suite3-cockpit-understanding.json)、[suite3-cockpit-patch-replay.json](suite3-cockpit-patch-replay.json)）：

1. **冷启动隔离与自动分母盘点**：
   - 快照提取 `866` 个洁净文件（树 SHA-256 `d0ce3307b34b`），自动拦截根 `.env` 敏感凭据（`blocked_secret_files=1`）；
   - `extract_v4.py` 零手写提取出 **`55` 条 TS 路由**、**`13` 处守卫**、**`12` 张 SQLite 表**，Tarjan SCC 模块循环依赖数 **`0`**；
   - 新生成的 [packs/cockpit/](../packs/cockpit/AGENTS.md) 一次性通过 `verify_pack_v4.py --check-single-read-index --strict-v4`（**`0` 错误**）。
2. **Vitest 无答案理解自验证（全部命中）**：
   - `CK-U1-SEAL-DONE-IDEMPOTENCY`（`workspaceSeal.ts:74` 已 `done` 状态拒绝重复收口）：**`VERIFIED`**；
   - `CK-U2-TOKEN-BUDGET-PER-CHANNEL-EXCEED`（`tokenBudget.ts:57` 输出通道独立熔断）：**`VERIFIED`**；
   - `CK-U3-PENDING-GATE-SINGLE-FLIGHT`（`pendingGate.ts:19` 同 `runId` 单飞防覆盖）：**`VERIFIED`**；
   - `CK-U4-HOLLOW-CONTROL`（空壳断言负对照）：**`SUPERFICIAL_TAUTOLOGY`（拦截）**。
3. **Vitest L6 双版本补丁回放（`TokenBudget.add` 负增量单调性保护）**：
   - **缺陷草稿**（钳制负增量但把双通道独立上限误合并为 `used >= totalLimit`）：**`VETO_CONTRACT_REGRESSION`**；
   - **终稿补丁**（钳制负增量并保持单通道独立超限契约，SHA-256 `62903d415c09`）：**`PROMOTE`**。
