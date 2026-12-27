# CodingAgent · 数据模型、Redis、COS CAS 与错误码真值（V3）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 确定性账本：[generated/forge-inventory.json](generated/forge-inventory.json) · [generated/errors-inventory.json](generated/errors-inventory.json) · DDL 深度约束：[details/forge-bootstrap-config-ddl.md](details/forge-bootstrap-config-ddl.md)

## 1. 全仓 22 张 MySQL / TDSQL 表（`servers/forge-agent/deploy/sql/`）`[Script][Read]`

| 域（DDL 文件） | 表数 | 表名与核心主键 / 唯一键 / 分片约束 |
|---|---|---|
| **积分账本** (`servers/forge-agent/deploy/sql/point_usage_mysql.sql`) | **3** | `forge_point_usage_run`（UK `uk_run(app_id, message_id)`）、`forge_point_usage_run_ref`（PK `(app_id, run_id)` + FK 指向 `forge_point_usage_run(app_id, message_id)`）、`forge_point_usage_call`（UK `uk_call(app_id, message_id, call_id)`）；`PointUnitScale = 1_000_000`，增量向上取整（`CeilPoints`），批量对账上限 `MaxCallReconQueryIDs = 100` |
| **Checkpoint** (`servers/forge-agent/deploy/sql/checkpoint_tdsql.sql`) | **1** | `forge_agent_checkpoints`（18 列，`shardkey=user_id`；UK `uk_forge_agent_checkpoint_generation(user_id, checkpoint_id)`；ID `ctx-<sha256[:6] hex>-<20位gen>`） |
| **Runner 会话** (`servers/forge-agent/deploy/sql/runner_session_tdsql.sql`) | **6** | **5 张 `shardkey=user_id` 分片表**：`forge_agent_session_states`、`forge_agent_session_events`、`forge_agent_session_track_events`、`forge_agent_session_summaries`（3 列收窄 `VARCHAR(128)` 满足 InnoDB 3072B 索引上限）、`forge_agent_user_states`；**1 张广播表例外**：`forge_agent_app_states`（`shardkey=noshardkey_allset`，PK `(id)`） |
| **上下文栅栏** (`servers/forge-agent/deploy/sql/context_command_tdsql.sql`) | **1** | `forge_agent_history_fences`（固定 5 列 `user_id, app_name, session_id, holders, updated_at`，PK `(user_id, app_name, session_id)`，`ENGINE=InnoDB`，`shardkey=user_id`） |
| **Goal 控制面** (`servers/forge-agent/deploy/sql/goal_mysql.sql`) | **11** | **禁 TDSQL 分片，须独立 MySQL 8.0**（因 `claim` 依赖跨表 `JOIN ... FOR UPDATE SKIP LOCKED`）：`goal_runs`（UK `uk_goal_request(user_id, session_id, request_id)`）、`goal_session_locks`（PK `(user_id, session_id)`）、`goal_inputs`（UK `uk_goal_input_message(goal_id, client_message_id)`）、`goal_web_input_receipts`（PK `(goal_id, input_seq)`）、`goal_turn_submissions`（PK `(goal_id, work_item_id, attempt, epoch)` + UK `(goal_id, submission_id)`）、`goal_work_items`（UK `uk_work_item_goal(goal_id)`）、`goal_workers`、`goal_evidence`、`goal_checkpoints`、`goal_events`（PK `(goal_id, seq)`）、`goal_turn_runs`（PK `(goal_id, attempt, app_id, message_id)`）。隔离级别 **`READ COMMITTED`**，`inLeaseTx` 对 MySQL 死锁 `1213` 重试最多 **`4` 次**（⚠️ `ClaimWorkItem` 用 `inTx` 未包重试） |

- **TDSQL 运行期守卫**（`servers/forge-agent/runtime/session/service.go:135-138`、`servers/forge-agent/runtime/session/service.go:360`、`servers/forge-agent/runtime/session/service.go:419-499`、`servers/forge-agent/runtime/session/service.go:513` `tdsqlGuard`）：`user_id` 必为纯 ASCII 且 `≤255`，`session_id` / `app_name` `≤128` runes；**整会话所有事件累计 `SUM(JSON_STORAGE_SIZE(event))`** 达 `scrubTriggerBytes = 16 MiB` 触发清理（单事件 scrub 扫描阈值为 `>64 KiB`、`LIMIT 512`）、达 `maxEventBytes = 64 MiB` 硬拦截。
- **Schema 迁移与时区策略**：`GET_LOCK(?, 30)` 咨询锁（`goal`/`point` 自动补齐超时 `2m`，`FORGEAGENT_GOAL_SCHEMA_ACTION = ""|check|plan|apply`）；`SET SESSION lock_wait_timeout=5`（⚠️ 未 `defer` 复位，`servers/forge-agent/infra/mysql/schema.go:86`）；`servers/forge-agent/infra/mysql/mysql.go:131-145` 提供两种模式——仅 Goal 池用 `TimeUTC`（强制 `ParseTime + UTC + time_zone='+00:00'`），而**会话与 checkpoint 共享 TDSQL 池**在 `servers/forge-agent/runtime/agent/service.go:625` 显式用 `mysqldb.TimeKeepDSN`（空操作，保留原 DSN 时区不改写为 UTC）。

## 2. Redis Key 空间与 TTL 契约 `[Read]`

| Key 前缀 | 写入方 / 用途 | TTL / 语义 |
|---|---|---|
| `run:events:<runID>` | `servers/forge-agent/orchestration/webv2/stream_bus.go` XADD 事件流（用 `Pipeline` 非 `TxPipeline` 因 proxy/Cluster 拒 `MULTI/EXEC`） | `24h`，`MAXLEN ~ 200000` |
| `run:inbox:{<runID>}` / `run:inbox:dedup:{<runID>}` | 同槽 Hash Tag `{<runID>}` Lua `pushInboxLua`（要求 `run:active=="running"`） | `24h` |
| `run:active:{<runID>}` | 值 `"running"`/`"sealed"`；`TryClaimRunActive` / `RenewRunActive` / `MarkRunSealed` | `90s`（心跳 `30s`） |
| `run:cancel:<runID>` | 跨副本取消意图（⚠️ 跨仓差异：Web 侧写 `24h`，CA 写 `5m`） | **`5m`** |
| `run:ctrl:<runID>` | PubSub 唤醒通道（`cancel`/`steer`/`done`，缓冲 `16`）；HTTP `cancel` 的 `WaitRun` 监听 **`"done"`** | 无（`controlSubAckTimeout=2s`） |
| `run:finalized:<runID>` / `run:finalized:done:<runID>` | **`servers/forge-agent/orchestration/webv2/run_finalized.go:24-26`**（非 `servers/forge-agent/orchestration/webv2/stream_bus.go`）：ChatHost 终态落盘等待标记与 PubSub（`WaitRunFinalized` 兜底重查 `3s`，**非 `cancel` 收敛信号**） | 随 run |
| `preview:route:<convID>` | **`servers/forge-agent/orchestration/webv2/stream_bus.go:20`、`servers/forge-agent/orchestration/webv2/stream_bus.go:28`、`servers/forge-agent/orchestration/webv2/stream_bus.go:187`**：预览路由（`dev_server`/`static_cos`，Lua CAS + 单调 `UpdatedAtMs`，重试 `8` 次） | `30m` |
| `sandbox:session:<sid>` | `servers/forge-agent/sandbox/cloudsandbox/ags_session_store.go` AGS 会话记录（⚠️ 含明文 `envd_token`/`traffic_token`） | 默认 `1800s` / `KeepTTL` |
| `secreview:v3:*` | `servers/forge-agent/orchestration/webv2/security_review.go` 安全审核缓存（旧 v2/新 v4 仍沿用 `v3:` 前缀） | `24h` |
| `checkpoint:{<16位sha256hex>}:<prefix>:history`/`:active` | `servers/forge-agent/runtime/context/checkpoint/store.go:219-223` 同槽 Hash Tag Lua CAS | 取 `EffectiveTTLSec` |
| `forge:emergency_fit_overlay:v4:*` | `servers/forge-agent/runtime/context/request_budget.go`（旧 `v3:`） | 随会话 |

> **非 Redis 状态前缀（落会话状态表）**：`craft:command:*`（`CommandStatePrefix = "craft:command:"`，`servers/forge-agent/runtime/session/history_fence.go:18-19`、`servers/forge-agent/runtime/session/history_fence.go:41-49`）与 `craft:web:cmd:*` 为 **`session.StateMap` 字段前缀**（随会话存于 TDSQL 会话状态表，**不是 Redis Key**；`history_fence` 租约 `30m` / `web_conv_state` 命令幂等）。

## 3. COS V2 CAS 快照对象布局与限额 `[Script][Read]`

- **对象布局**（`servers/forge-agent/sandbox/cloudsandbox/snapshot_ops.go`）：`blobs/{sha256}`、`snapshots/{appID}/{revID}/tree.json`、`snapshots/{appID}/{revID}/head.tar.zst`、`preview/{appID}/{revID}/*`、`ds/{appID}/{revID}/code.json`。
- **上传与恢复顺序**：16 路并发上传去重 `blobs/*` → 写 「tree.json」 → 写 `head.tar.zst`（`ForkSnapshot` 不复制 blobs）；读快照优先 `head.tar.zst` → 404 回退 「tree.json」 + `blobs/*`（`servers/forge-agent/sandbox/cloudsandbox/ags_hydrate.go:309-323`）。
- **默认上限**（`servers/forge-agent/sandbox/cloudsandbox/limits.go:6-25`）：
  - **写侧**：文件数 **`5,000`**、单文件 **`32 MiB`**、工作区总量 **`64 MiB`**、单资产上传 **`32 MiB`**、远端读 **`128 MiB`**、构建同步 **`10,000` 文件 / `128 MiB`**、技能 zip **`512` 文件 / `32 MiB`**、代理 body **`20 MiB`** / multipart **`220 MiB`** / resp **`40 MiB`**。
  - **读侧保底（`ReadEffective`）**：单对象 **`256 MiB`**、单文件 **`256 MiB`**、工作区总量 **`512 MiB`**、文件数 **`10,000`**。
  - **Web V2 请求体**：默认 `max(24 MiB, ProxyDefault+4 MiB)`，`edit-commit` 为 `MaxWorkspaceTotalBytes*3/2+4 MiB`；单次 Claim `max_body_bytes` 规则（`servers/forge-agent/api/webv2/handler.go:92-100` `resolveClaimBodyLimit`）：`>512 MiB` 截顶至 `512 MiB`，**`<1 MiB`（含正小值）回退至路由默认值 `fallback`（24 MiB / 100 MiB），并非钳位到 1 MiB**；`validSnapshotSegment` 限 `len<=128`、禁 `..`。

## 4. 错误码唯一真值（`spec/errors.json`）与 HTTP 状态映射 `[Script][Read]`

- 精确总数：**142 条**，范围 **`70002–70507`**，**0 碰撞**，与 `servers/forge-agent/docs/ERROR_CODES.md` **142/142 对齐**：
  - `business`：**62 条**（`70002–70318`）；`internal`：**73 条**（`70101–70414`）；`connection`：**7 条**（`70501–70507`）。
- **僵尸码**：`ErrCraftHistoryBindingUnavailable`（`70041`）非测试代码零处返回。
- **Web V2 HTTP 状态码映射**（`servers/forge-agent/api/webv2/handler.go:283-310` `httpStatusForErr`）：
  - `429`：`ErrConcurrencyLimit`；
  - `503`：`ErrDependencyUnavailable`/`ErrRunUnavailable`/`ErrServerShutdown`；
  - `409`：`ErrDuplicateRunID`/`ErrConflict`/`ErrRunAlreadyActive`/`ErrCraftHistoryBindingUnavailable`/`ErrCraftHistoryMigrationRequired`/`ErrSessionForkParentBusy`/`ErrResumeSessionUnavailable`/`ErrInteractionStale`；
  - `404`：`ErrResourceNotFound`/`ErrGoalNotFound`/`ErrRunNotFound`/`ErrSessionNotFound`/`ErrSessionForkParentNotFound`；
  - `401`/`403`/`413`/`400` 分别对应未授权、拒权、超体（`ErrRequestBodyTooLarge`/`ErrFrameTooLarge`）与入参错；其余默认 **`500`**。
- **七彩石公共凭据**：加载 `["common/app.yaml", "common/model.yaml"]` + `RAINBOW_PERSONAL` 覆盖（`servers/forge-agent/infra/config/loader.go:25`）；共用 `appID = v1_rb5_d53171fd-01cb-466c-be98-10ecf`、`userID = 864728405f224e8a983096c109fa0a16`（仅 `RAINBOW_USER_KEY` 走 env）。
