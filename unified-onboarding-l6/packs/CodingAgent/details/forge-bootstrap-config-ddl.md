# CodingAgent · 启动装配、运维配置与 DDL 设计约束明细（V3 无损附录）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 确定性账本：[../generated/forge-inventory.json](../generated/forge-inventory.json) · [../generated/dep-graph.json](../generated/dep-graph.json)

## 1. `servers/forge-agent/trpc_go.yaml` 与 `servers/forge-agent/trpc_env.go` 启动变量机制 `[Script][Read]`

- **严禁 `${VAR:-default}` 语法**（`servers/forge-agent/trpc_env.go:3-8`）：`servers/forge-agent/trpc_go.yaml` 是唯一一份框架配置，但 tRPC-Go 的 `internal/expandenv` 仅支持 `${VAR}`；若写成 `${VAR:-default}` 会把整段视为变量名并**静默替换为空串而不报错**（端口变 0、分组变空）。
- **默认值注入时机**（`servers/forge-agent/trpc_env.go:31-73`、`servers/forge-agent/main.go:35-38`）：所有本地开发默认值统一定义于 `trpcEnvDefaults` 与 `applyTRPCDefaults()`（并派生 `RAINBOW_CACHE_FILE`、`WEB_INTERNAL_TARGET`、`POD_NAME`），必须在 `servers/forge-agent/main.go` 调用 `trpc.NewServer()` **之前**执行；外部（Helm）已注入变量一律保留优先。
- **三类刻意不设默认值的变量**（`servers/forge-agent/trpc_env.go:25-30`）：
  1. **`RAINBOW_USER_KEY`**：密钥必须外部注入，缺失须 fail-fast 报错（`"UserKey field is empty"`）；
  2. **`POLARIS_NAMESPACE` / `POLARIS_ENV`**：本机开发直连留空，集群由 Helm 注入；
  3. **`POLARIS_BASE_ENV`**：泳道总开关，空即关闭，仅开启泳道的环境注入。
- **出站 `LightGameAI mainserver` 选址与凭据**：
  - **HTTP 工具箱（`/internal/forge-toolbox/*`）**：装配于 `servers/forge-agent/api/webv2_wire.go:36-49`，`RAINBOW_ENV_NAME=Dev` 直连 `http://127.0.0.1:8082`，其余走 `polaris://trpc.lightgameai.mainserver.HttpService`，请求头带 **`Lightgameai-Internal-Token`**（`servers/forge-agent/orchestration/webv2/skill_toolbox.go:30`）。
  - **原生 tRPC（`InternalService`）**：`defaultWebInternalTarget()`（`servers/forge-agent/trpc_env.go:49-54`）仅看 `RAINBOW_ENV_NAME=Dev`（Dev `ip://127.0.0.1:8083`，其余 `polaris://trpc.lightgameai.mainserver.InternalService`）；客户端中间件 **`api/middleware/webinternalauth`**（`web_internal_auth`）自动注入 metadata **`lightgameai-internal-token`**。YAML 中新增 callee 须复用锚点 `<<: *web_internal`，**严禁写死 `callee_metadata`**（环境路由只能由调用点 `envchain.ClientOpts` 决定）。

## 2. 静态上下文打包差异（`Dockerfile` vs `make build-linux`）与 Mobile 7 Profiles `[Script][Read]`

- **发布镜像 vs 本地热更**（`deploy/docker/release/Dockerfile:47-50,62-63`、`Makefile:95-99`、`servers/forge-agent/embed_static.go:1-40`、`servers/forge-agent/capabilities/contextbundle/paths.go:131-195`）：
  - **正式发布 `Dockerfile`**：编译时**不加** `-tags embedstatic`，将 `servers/forge-agent/static` 与二进制同级拷入 `/data/code/static`，运行期由 `os.Executable()` 派生 `<binary_dir>/static`；`USER 10001` 直接以 `forge_agent` 作 PID 1 承接 `SIGTERM`。
  - **`make build-linux`（个人测试热更）**：传入 `-tags embedstatic` 编译 `servers/forge-agent/embed_static.go`（`//go:embed all:static`，含 `.agents` 隐藏目录），进程启动后由 `servers/forge-agent/capabilities/contextbundle/paths.go` 解压至临时目录 **`forgeagent-static-*`** 读取。
- **Mobile 创作 4 阶段与 7 个上下文资源 Profile**（契约常量 `servers/forge-agent/domain/runinput/context_binding.go:10-25`；`servers/forge-agent/capabilities/contextbundle/paths.go:78`、`servers/forge-agent/capabilities/contextbundle/paths.go:108-116` **动态遍历** `runinput.MobileContextResources()`/`MobileContextDirectory()`，无硬编码映射表）：
  - **4 阶段**：`routing`（`MobileRouting`，路由器模型 `mobile-router`）、`planning`（`MobilePlanning`）、`start`（`MobileStart`）、`production`（`MobileProduction`）。
  - **7 Profile → `static/team_agent_context/mobile/<dir>/.agents`**：
    1. `clarifier-mobile` → `clarifier` / `clarifier`
    2. `js-mobile` → `js` / `js`
    3. `js-mobile-quiz` → `js` / `js-quiz`（`fun_quiz`）
    4. `js3d-mobile-quiz` → `js3d` / `js-quiz`（`fun_quiz`）
    5. `js-mobile-story` → `js` / `js-story`
    6. `js-mobile-dressup` → `js` / `js-dressup`（`dress_up`）
    7. `js3d-mobile` → `js3d` / `js3d`

## 3. 泳道环境链（`infra/envchain`）自动跳过的 4 个共享库后台任务 `[Script][Read]`

泳道与基线共享数据库，`envchain.SkipOnLane`（`servers/forge-agent/infra/envchain/chain.go:88-96`）在泳道副本上跳过 4 个写库扫表任务：
1. `platform points charge retry` — `servers/forge-agent/api/points_billing.go:33`（平台积分扣费重试）
2. `point usage stale reconciler` — `servers/forge-agent/platform/pointusage/mysql.go:110`（积分陈旧记录对账）
3. `goal reaper` — `servers/forge-agent/runtime/agent/goal_experts.go:87`（Goal 后台收割器）
4. `checkpoint ttl cleanup` — `servers/forge-agent/runtime/context/checkpoint/store.go:327`（Checkpoint TTL 清理）

## 4. Galileo / Rainbow / Langfuse+CLS 运维配置要点 `[Read]`

- **Galileo（`servers/forge-agent/trpc_go.yaml:50-69`、`servers/forge-agent/trpc_go.yaml:147-148`、`servers/forge-agent/trpc_go.yaml:168-196`）**：
  - 远程日志必须同时在 `plugins.log.default` 显式加 `writer: galileo`（仅开 `logs_config.enable` 无效）；
  - 采样覆写必须配 `config.version: 1`（`>0`），否则本地 `fraction: 1`、`deferred_sample_slow_duration_ms: 1000`、`disable_trace_body: true` 会被远端默认 `0.0001` 覆盖；
  - 持续 pprof 依赖 `/debug/pprof/*` 与默认 `ADMIN_PORT=9028`，`write_timeout: 60000`（60s）为 30s CPU profile 留 1 倍写超时余量防止截断；生产**必须显式注入 `ADMIN_PORT=0`**（不注入会由 `servers/forge-agent/trpc_env.go:39`、`servers/forge-agent/trpc_env.go:85` 兜底为 `9028`），经框架 `WithSkipServe` 关闭 pprof。
- **Rainbow 七彩石（`servers/forge-agent/trpc_go.yaml:152-166`、`servers/forge-agent/infra/config/loader.go:49-97`、`servers/forge-agent/infra/config/loader.go:177-242`、`servers/forge-agent/main.go:40-42`、`servers/forge-agent/main.go:58-65`、`servers/forge-agent/main.go:97`）**：
  - 开 `is_remote: true` 供运行期多副本模型准入补拉 `RefreshModelConfig`（`3s` 超时 / `1s` 频控）绕过本地滞后 Watch 缓存直接拉取服务端；
  - 依次读分组 `forgeagent` 下 「common/app.yaml」、「common/model.yaml」，并在配置 `RAINBOW_PERSONAL` 时做字段级覆盖；启动期 `config.Get()` fail-fast，并注册 `RegisterReloadPreparation(agentSvc.PrepareSystemModelAdditions)` 与 `telemetryCtrl.ApplyConfig` 热更钩子。

## 5. MySQL / TDSQL DDL 设计动机与硬约束 `[Script][Read]`

- **TDSQL 会话库（`servers/forge-agent/deploy/sql/runner_session_tdsql.sql:18-120`）**：
  - **分片 vs 广播表**：5 张会话/用户表（`session_states`、`session_events`、`session_track_events`、`session_summaries`、`user_states`）+ `checkpoints` + `history_fences` 均按 **`shardkey=user_id`** 分片；唯一例外 **`forge_agent_app_states`** 为广播表（`shardkey=noshardkey_allset`，PK `(id)`）。
  - **`session_summaries` 收窄 `VARCHAR(128)` 原因**：TDSQL 要求唯一索引必须包含 `shardkey`；加入 `user_id(255)` 后 `(128×3 + 255) × 4 = 2556 < 3072` 字节，刚好不超 InnoDB 索引长度上限。
  - **TDSQL 不可违背硬约束**：`shardkey=user_id` 必在建表语句末尾、必含于主键与所有唯一索引、`shardkey` 值必为纯 ASCII 且不可 `UPDATE`、索引总长 `< 3072B`（utf8mb4 4B/字）、库默认字符集 `utf8mb4`。
  - **运行期守卫 `tdsqlGuard`**（`servers/forge-agent/runtime/session/service.go:135-138`、`servers/forge-agent/runtime/session/service.go:360`、`servers/forge-agent/runtime/session/service.go:419-499`、`servers/forge-agent/runtime/session/service.go:513`）：`user_id` 纯 ASCII `≤255`，`session_id`/`app_name` `≤128` runes，**整会话事件累计 `SUM(JSON_STORAGE_SIZE(event))`** 达 `scrubTriggerBytes=16MiB` 触发清理（单事件扫描 `>64KiB`/`LIMIT 512`）、达 `maxEventBytes=64MiB` 硬拦截。
- **Goal 独立 MySQL 8.0 实例原因（`servers/forge-agent/deploy/sql/goal_mysql.sql:3-23`、`servers/forge-agent/orchestration/goal/store/store.go:31`、`servers/forge-agent/orchestration/goal/store/store.go:80-127`）**：
  - Worker 领任务依赖跨表加锁 `goal_work_items JOIN goal_runs JOIN goal_workers ... FOR UPDATE SKIP LOCKED`，在 TDSQL 分片下不成立，且独立库可隔离长事务与 reaper 扫表（预算聚合经 `goal_turn_runs` 在积分库汇总）。
  - 事务隔离级别统一 `READ COMMITTED`；`inLeaseTx` 遇 MySQL 死锁 `1213` 最多重试 **`4` 次**（`leaseTransactionAttempts`）；⚠️ `ClaimWorkItem` 调 `s.inTx` 未包 `inLeaseTx`。
