# CodingAgent · 常见变更配方（Change Recipes · V3）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 改动前先查 [generated/dep-graph.json](generated/dep-graph.json) 评估影响半径，改完按 [generated/test-map.json](generated/test-map.json) 跑最小单测命令。

## 1. 新增 / 修改 `forge-agent` 错误码
1. 编辑仓库根 `spec/errors.json`（先查重，范围 `7\d{4}`，`Err` 前缀，分 `business` / `internal` / `connection`）。
2. 同步更新 `servers/forge-agent/infra/errorcode/codes_gen.go` 与 `servers/forge-agent/docs/ERROR_CODES.md`；若需非 500 HTTP 映射同步核对 `servers/forge-agent/api/webv2/handler.go:283-310` `httpStatusForErr`。
3. 业务代码红线：必用 `infra/errorcode`，禁 `fmt.Errorf`/`errors.New`/`trpc errs.{New,Newf}`，禁 `errorcode.Errorf` 静态 `%w` 或嵌套包装；自产错跨层直接透传，上层用 `errorcode.CodeOf(err)` 判码。
4. 验证：`cd servers/forge-agent && go test -mod=readonly -count=1 ./quality/...`（`TestErrorCodeDoc`（`servers/forge-agent/quality/error_code_doc_test.go:30`））与跨仓 历史工具 verify_cross_repo.py。

## 2. 新增沙箱 → `mainserver` 平台代理路由
1. 核心改码：`servers/forge-agent/orchestration/webv2/platform_proxy.go` 白名单 `switch` 重写到 `/internal/forge-toolbox/...`；仅当改动 `/_platform/*` 前缀、分块上限或流式帧协议时才同步改 `sandbox/cloudsandbox/ags_platform_relay.{mjs,go}`。
2. 安全红线：路径过 `isSafeProxyPath`；限 HTTP Method；显式设 `allowQuery` 与 `validateConvQuery`（涉会话资源须**遍历全量** `conversation_id` 参数防 HPP，勿复刻 B-07 缺陷）；保持 9 个禁头 + `x-artifact-*` 与禁重定向（`http.ErrUseLastResponse`）；凭据仅由宿主机注入 `Lightgameai-Internal-Token`/`X-Forge-User-Id`/`X-Forge-Conversation-Id`。
3. 跨仓上线顺序：**先上线 `LightGameAI mainserver` 对应 `/internal/forge-toolbox/*` 端点**，再发布 `forge-agent` 放开白名单（N / N-1 两段式兼容）。
4. 验证：`cd servers/forge-agent && go test -mod=readonly -count=1 ./orchestration/webv2/...`。

## 3. 在 `servers/forge-agent/trpc_go.yaml` 新增 `${NEW_VAR}` 或 `InternalService` tRPC callee
1. **新增 `${NEW_VAR}`**：因 tRPC-Go 不支持 `${VAR:-default}`，必须在 `servers/forge-agent/trpc_env.go` 的 `trpcEnvDefaults` 或 `applyTRPCDefaults()` 补齐默认值（除非刻意要求 fail-fast/空开关），并同步 Helm 注入表。
2. **新增 `InternalService` callee**：复用锚点 `<<: *web_internal`（继承 `web_internal_auth` 与 `${WEB_INTERNAL_TARGET}`），**严禁在 YAML 中写死 `callee_metadata`**（env 路由由调用点 `envchain.ClientOpts` 控制）；同步更新 `servers/forge-agent/trpc_config_files_test.go:165` 的内部客户端计数断言。
3. 验证：`cd servers/forge-agent && go test -mod=readonly -run TestTRPCConfig .`。

## 4. 调整 Web V2 滚动发布优雅停机时长（如延长至 5 分钟）
只改 `servers/forge-agent/trpc_go.yaml` **不够**（`max_close_wait_time` 已为 `36060000ms` 仍会被 `15s` 强杀），必须协同核改 4 处：
1. `servers/forge-agent/trpc_go.yaml:40-49`：`close_wait_time`（框架段上限 `10s`）与 `max_close_wait_time`（≥ 目标窗口）；
2. `servers/forge-agent/api/webv2_wire.go:223-229`：`RegisterOnShutdown` 硬编码的 `20*time.Second` 须放大覆盖目标窗口（如 `5m+`）；
3. `servers/forge-agent/orchestration/webv2/orchestrator_lifecycle.go:42-65`：`Shutdown` 按 `rem - min(5s, rem/2)` 触发 `cancelAll()` 及 `<-wgDone` 阻塞上限；
4. 部署层核对：K8s `terminationGracePeriodSeconds` / Helm 总停机预算 ≥ 总停机时间，且容器保持 `USER 10001` 以 `forge_agent` 作为 PID 1 直收 `SIGTERM`（本地脚本注意 `scripts/run_forge_agent.sh` 的 `15s → SIGKILL`）。

## 5. 修改 MySQL / TDSQL 表结构（积分 / Goal / 会话 / Checkpoint / 历史围栏）
1. 同步更新 `servers/forge-agent/deploy/sql/` 生产 DDL 与 `deploy/docker/local-dev/mysql-init/`（`servers/forge-agent/deploy/docker/local-dev/mysql-init/01-point-usage-schema.sql`、`servers/forge-agent/deploy/docker/local-dev/mysql-init/03-checkpoint-schema.sql`、`servers/forge-agent/deploy/docker/local-dev/mysql-init/04-goal-schema.sql`）；生产积分 DDL 禁写 `CREATE DATABASE`/`USE`；历史围栏同步 `servers/forge-agent/runtime/session/history_fence_schema.go` 列探测与 `StandaloneMySQL` 方言；会话 DDL 对齐框架 `trpc-agent-go/session/mysql`；新增表/列核对 `servers/forge-agent/point_usage_schema.go`/`servers/forge-agent/goal_schema.go` `//go:embed` 与 `servers/forge-agent/orchestration/goal/store/store.go` 表清单。
2. TDSQL 硬约束：`shardkey=user_id` 置于语句末、含于主键与所有唯一索引、纯 ASCII 不可 `UPDATE`、索引总长 `< 3072B`、字符集 `utf8mb4`。
3. 验证：`cd servers/forge-agent && go test -mod=readonly -count=1 ./quality/...`（确认 `servers/forge-agent/quality/schema_consistency_test.go` 未因缺缓存 `t.Skipf`）。

## 6. 新增工具、6+2 分层重构与子模块提交
- **新增工具 & 遵守 6+2 分层**：工具放 `capabilities/tools/`（`tools/goal`/`visualqa` 禁引根 `capabilities/tools`；`servers/forge-agent/capabilities/tools/visualqa/tool.go` 已 **999 行** 须拆分）；生产文件 ≤ 1,000 行（软 600）、全仓函数参数 ≤ 5（超 5 封 struct）。`orchestration/chat` 禁引 `runtime/agent`、`domain/sse`、`forge_agent` pb——须在 `orchestration/chat` 定义窄 Port 接口放 `chat.Dependencies`，由 `servers/forge-agent/api/chat_assembly.go` 注入实现，SSE 转换留在 `api/httpsse` 或 `api/webv2`。
- **新增 HTTP/Web V2 接口**：普通 HTTP 路由常量加 `servers/forge-agent/domain/constants/routes.go`、绑定对应 HMAC 域并注册在 `servers/forge-agent/api/register.go`；**Web V2 快照子路由（`/forge_agent/internal/snapshots/*`）无需修改 `servers/forge-agent/api/register.go`**（`servers/forge-agent/api/webv2_wire.go:79` 已按 `strings.HasPrefix(p, constants.PathWebV2Snapshots+"/")` 通配转发），只需在 `servers/forge-agent/api/webv2/handler.go` 中调用 `registerSnapshot` 挂载。
- **更新 `team_agent_context` 子模块**：**先在子模块仓内提交并经授权推送** → 再更新父仓 gitlink；若子模块处于 detached HEAD 且有未推送提交或在其他分支，**先停下询问用户**；提交信息末行独占 `--story={story_id} {description}`。
