# Craft Web · 常见变更配方（Change Recipes）

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 改动前先查 [generated/dep-graph.json](generated/dep-graph.json) 评估影响半径，改完按 [generated/test-map.json](generated/test-map.json) 跑最小验证命令；跨仓联调见 [../cross-repo-contracts.md](../cross-repo-contracts.md)。每类变更给出：**必改文件 + 派生/生成命令 + 必跑验证 + 黄金样板**。

## 1. 新增 / 修改后端 HTTP 接口

- **改动清单**：
  1. `backend/biz/errcode/errcode.go`（如需新码：**先 `grep` 查重**，防撞 `10001`/`10145–10150`）+ `backend/biz/errcode/metric.go`（分类到 `bizFailCodes` 或 `timeoutCodes`）。
  2. `backend/biz/models/` → `backend/biz/repository/` → `backend/biz/service/`（严格 `工作流 → 实体/能力 → repository`）。
  3. 对应进程 handler & 路由注册（如 `app/mainserver/internal/module/*/module.go`、`backend/app/chathost/internal/transport/router.go`）。
  4. 七彩石配置：`routes` + `access_rules`（未登记路径网关默认只允许 `creator`）。
  5. 前端：`frontend/src/api/config.ts` + 对应域 `api/*.ts`（ops 则放 `ops/api/`）。
- **验证**：`go test ./<pkg>/...` + `./control.sh build <proc>` + `node script/verify-parity-contracts.mjs`。
- **注意**：`script/verify-parity-contracts.mjs` Check 1 不扫描 `/api/platform|query|opsperm|res|auth|lane|creatorroom|creatoranalytics|ws` 及动态拼接，需人工核对。

## 2. 新增数据库表 / 字段

- **改动清单**：
  1. 默认平台表：`backend/biz/models/<name>.go` + 在 `backend/biz/repository/database.go:24-236` `autoMigrateModels()` 注册。
  2. 若为 `chathost` 独占表：`backend/app/chathost/model/model.go`；若为 `webapi` 独占表：`backend/app/webapi/model/migrate.go`。
  3. 如需支持单独快速迁移，追加到 `backend/app/migrate/main.go:232-255` `-only` 白名单。
  4. 若表用于多租户/泳道 AIGC，确保 `BeforeCreate` 处理 `models.ResolveAigcEnv(ctx)`。
- **验证**：`TEST_MYSQL_DSN=... go test -tags integration ./biz/repository/...` + `./control.sh migrate [-only <table>]`。
- **黄金样板**：`backend/biz/models/point.go`（唯一幂等键设计）或 `backend/app/chathost/model/model.go`。

## 3. 修改 tRPC / protobuf 协议

- **改动清单**：
  1. 只编辑 `backend/proto/{aigc,inspiration,mainserver,moderation,points}/*.proto`（**勿手改 `*.pb.go` / `*.trpc.go`**）。
  2. 若修改 `points` / `moderation` / `inspiration`，同步执行 `tools/sync-internal-rpc.py` 更新 CodingAgent 侧（遵守 N / N-1 两段式兼容）。
  3. 同步消费者（如 `backend/proto/mainserver/mainserver.proto` → `backend/biz/aigcsubmit/queue_service_pipelines.go`）。
- **生成与验证**：`cd backend && ./control.sh build <受影响进程>`（或单包 `trpc create --protofile=<x>.proto --protocol=trpc --rpconly --nogomod --mock=false --domain=git.code.oa.com -o ./`）。

## 4. 修改 Web 聊天协议 / 流式事件（纯 JSON HTTP/SSE）

- **改动清单**：
  1. 后端：`backend/app/chathost/internal/core/types.go`（`TurnPayload`/`TurnInput`）→ `backend/app/chathost/internal/bff/turn_composer.go` → `backend/app/chathost/internal/bff/stream_consumer.go` / `backend/app/chathost/internal/bff/stream_accumulator.go` → `backend/app/chathost/internal/transport/chat_http.go`。
  2. 前端：`frontend/src/types/chat.ts`（**零运行时导出**，Check 9 强制）→ `frontend/src/api/chat.ts` / `frontend/src/api/stream.ts` → `frontend/src/stores/chat/events.ts` → `frontend/src/stores/chatStore.ts`。
  3. 跨仓联调：确保与 CodingAgent `forge-agent` 两段式兼容。
- **禁止**：在 `DisallowUnknownFields` 严格解码处直接解 protobuf `Attachment`（Check 2 拦截）。
- **验证**：`go test ./app/chathost/...` + `pnpm test -- src/stores/__tests__/chatStore.test.ts` + `script/verify-parity-contracts.mjs`。

## 5. 新增前端页面 / 路由 / Store

- **改动清单**：
  1. 路由：仅在 `frontend/src/router/index.ts`（或 `frontend/src/creator/routes.ts` / `frontend/src/creatorCenter/routes.ts`）登记；**若需游客免登录访问，必须同时加入 `GUEST_ALLOWED_ROUTES`**（仅设 `meta.public: true` 不够！）。
  2. Store：`frontend/src/stores/<name>Store.ts`，用户态 Store **务必**调用 `registerAccountReset`（`frontend/src/stores/accountLifecycle.ts`）。
  3. Composable：放 `composables/` 且命名必为 `use*.ts`（Check 9）；`components/` 顶层禁止直接放 `.vue`。
  4. 样式：核心创作区一律用 `--ui-*` token（定义源 `styles/themes/craft.css`），禁 `--color-*`、禁 `<style scoped>` 里写 `:global(A) B`（Check 10/11）。
  5. 弹窗/剪贴板：禁原生 `alert/confirm/prompt` 与裸 clipboard，用 `frontend/src/utils/clipboard.ts` 与 `frontend/src/utils/toast.ts`（Check 9）。
- **验证**：`pnpm run typecheck` + `pnpm test -- <file>` + `node ../script/verify-parity-contracts.mjs`。

## 6. 新增 `/ops` 管理端菜单页

- **改动清单**：
  1. API：ops 端点路径常量维护在 `frontend/src/ops/api/config.ts`（非主站 `frontend/src/api/config.ts`）；在 `frontend/src/ops/api/<domain>.ts` 新增并**显式导出到 `frontend/src/ops/api/index.ts`**（勿引主站 `stores/`/`composables/`）。
  2. 页面：`frontend/src/ops/pages/<Group>/<Page>.vue`（3D/公告只复用纯 Props/Emit 共享组件）。
  3. 导航与权限：`frontend/src/ops/navigation.ts` 加 `OpsNavKey` + 七彩石 `ops_perm.pages` 注册 + `backend/app/audit/` 对应接口与鉴权 + 网关 `access_rules`。
- **验证**：`pnpm run typecheck` + `pnpm build:dev` + `node ../script/verify-parity-contracts.mjs`。

## 7. 新增 / 修改积分规则或收费项

- **价格**：只改七彩石 `gamemeta/AigcPricing.csv`（禁代码硬编码价格）。
- **扣费/退款**：一律复用 `PointService` 方法并设唯一 `idempotency_key`；若新建关联资源，**保持先锁业务行再锁 `point_accounts` 的统一锁序**，避免触发 `hotspots-and-risks.md` 中的 AB-BA 死锁。
- **验证**：`go test ./biz/service/... -run Point`。

## 8. 新增 Redis Key 前缀

- 显式设置 TTL（无 TTL 必须注明释放时机与清理机制），跨进程写操作用 SetNX / Lua token 释放。
- 同步登记到 `backend/component/AGENTS.md` Redis 前缀表。
- 明确标注 Redis 故障时是 **fail-closed**（如防沉迷锁、鉴权）还是 **fail-open**（如 `FuncBan`、`aigc` 准入锁）。
