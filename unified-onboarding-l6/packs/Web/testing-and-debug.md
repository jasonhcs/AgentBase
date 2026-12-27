# Craft Web · 构建、测试、CI 门禁与排错指南

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 包级最小测试矩阵：[generated/test-map.json](generated/test-map.json)

## 1. 静态架构与契约门禁（`script/verify-parity-contracts.mjs`）

> 仓内 `AGENTS.md` 和脚本顶部注释只写了 Check 1–10，**实际执行 Check 1–11**（2026-12-24 实跑全部通过）：

| # | 检查项 | 覆盖范围与注意事项 |
|---|---|---|
| 1 | `checkApiRoutes` | `frontend/src/api` + `ops/api` 匹配正则的 `/api/*` 字面量与 `backend/**/*.go` 对账（**盲区**：漏扫 `/api/platform|query|opsperm|res|auth|lane|creatorroom|creatoranalytics|ws` 与动态 action 函数） |
| 2 | `checkStrictJsonAttachments` | `backend/app/**/*.go` 中严格 JSON 解码禁止直接解 protobuf `Attachment` |
| 3 | `checkRouterQueryConsumers` | 非 ops 路由 `query` 键须有消费方（`15` 键），另强检 `frontend/src/views/ResourceCenterView.vue` 读 `resource_id` |
| 4 | `checkVueSfcComponents` | 691 个 `.vue` `<template>` 的 PascalCase 标签均在 `<script>` 引入 |
| 5 | `checkTemplateDeadSkinRefs` | 拦截未声明的旧皮肤变量 `isV3` / `isV3Skin` / `isThemeV2` |
| 6 | `checkLightModeHardcodedColors` | 42 个浅色页禁裸 `rgba(255,255,255,` 与 `#141418`/`#22242e` |
| 7 | `checkResourcePickerProps` | 12 处 `ResourcePickerModal` / `ResourceLibraryDialog` 调用点属性契约 |
| 8 | Tarjan SCC 环依赖检测 | 1,447 个生产文件（静态 + 字面量动态 `import()`）要求 **SCC = 0** |
| 9 | 分层/目录/规范 | `LAYER_ALLOWED`、`ui/` 禁上行依赖、禁 `alert/confirm/prompt`、禁绕 `frontend/src/utils/clipboard.ts`、`composables/` 必 `use*.ts`、`components/` 顶层零 `.vue`、禁 13 个已删旧文件（`forbiddenLegacyFiles` 精确名单见 `details/auto-explicit-truths.md` §5；⚠️ `useAuth` 仅在 `.cursor/rules/frontend.mdc:49` 人工规范中，非 Check 9 自动拦截项）及 `api/client`、`frontend/src/types/chat.ts` 零运行时导出 |
| 10 | `--ui-*` token 防回流 | 222 文件禁 `--color-*`、禁未定义 `--ui-*`、`resources/` & `aigc/` 另禁 `--v2-`/`--v3-*` |
| 11 | `checkScopedGlobalSelectorLeaks` | （**未写入文档**）691 SFC 的 `<style scoped>` 禁 `:global(A) B` 泄漏 |

## 2. CI/CD 流水线（`.ci/`）

- **构建检测**（`.ci/build-check.yaml`）：MR 触发 + 每日 03:00 `master` 全量回归；涵盖 `frontend` + 10 后端服务（含 `gamestate`）。后端镜像 `ci-backend:1.24.13-1`（预热 Go/protoc/trpc/gcc）；前端 `ci-frontend:20-1`。
- **增量单测**（`.ci/scripts/unit-test.sh`）：
  - MR（`WEB_HOOK`）基于 `devops-virtual-branch` 与 `ORIG_HEAD` diff，按 `.ci/scripts/frontend-impact.mjs` 或 `.ci/scripts/go-impact/main.go` 选受影响用例（`backend/component/feedbackexport/defaults.json` 属**增量白名单**文件，走增量选测）；遇删除/移动、非白名单配置/proto 改动或分析失败时**回退全量**。
  - 前端跑 `pnpm test --maxWorkers=4`；后端先全量生成 proto，再 `go test`（`go-sqlite3` 强依赖 `gcc`）。
- **部署环境流水线**：`.ci/devidc_testidc.yaml`、`.ci/pre.yaml`、`.ci/prodqq.yaml`、`.ci/prodwoa.yaml` 均继承 `.ci/templates/bcs.yaml`（V13）。⚠️ **`gamestate` 仅在模板 checkbox 中，尚未加入默认 `SERVICES` 数组；`.ci/prodqq.yaml` 与 `.ci/prodwoa.yaml` 的 `SERVICES` 存在重复项**（见 `hotspots-and-risks.md`）。

## 3. 测试规模与跑法

- **规模与实测状态**（`generated/repo-map.json` / `generated/test-map.json`）：共 **1,725** 个测试文件（Go `1,178`、FE `535`、Python `12`）。`[Exec]` 2026-12-24 实测：`node script/verify-parity-contracts.mjs`（Check 1–11 全绿）；`go test -mod=readonly -short -count=1 ./biz/errcode/... ./component/agentserver/... ./app/chathost/... ./app/gateway/...` 16/16 测试包全 PASS。⚠️ 注意 `backend/proto/inspiration` 仅提交 `.proto` 未入库 「.pb.go」/「.trpc.go」，未执行 `./control.sh build`（`gen_proto`）前无法直接编译 `app/mainserver` 或全量 `./...`。
- **隔离原则**：
  - `backend/biz/repository` MySQL 用例只连 `TEST_MYSQL_DSN`；未设置时普通 `go test` 跳过，`-tags integration` 下直接失败。
  - `docker-compose.dev.yml` 支持 `profiles: ["isolated"]` 拉起专用 `mysql:8.0` / `redis:7` / `elasticsearch:8.17.1`（不映射宿主端口）。
  - `frontend` 用 Vitest 4 + jsdom 26；`frontend/rtxSelectAliases.ts` 在缺内网 `@tencent/cros-ui` 源时自动注入虚拟模块，保障单测通过。
- **单点快测**：
  - Go 单包/单用例：`cd backend && go test ./app/chathost/internal/bff -run TestFinalize`
  - 前端单文件：`cd frontend && pnpm test -- src/stores/__tests__/chatStore.test.ts`
  - `js-ds-shell`：`cd backend/game/js-ds-shell && npm test`

## 4. 本地开发与常用排错锚点

- **编译与启动顺序**（`backend/control.sh:388-399`、`backend/control.sh:430-455`、`backend/control.sh:484-493`）：`build` 执行 `gen_proto → sync_config → _build_batch`（失败回退逐服务重编）；`start` 不执行 `gen_proto`/`_build_batch`（仅 `build` 与 `up` 编译），先 `preempt_foreign`（⚠️ 会杀同机其它 checkout 同名实例）→ 并行起 7 个常驻进程 → 最后起 `gateway`（启动前自动同步 `sync_config`）。日志在 `backend/bin/log/<proc>.out`；`migrate` 靠 grep stdout 完成标记（`AutoMigrate 完成` 等）判成败。
- **环境变量陷阱**：`backend/.env` 提供 `RAINBOW_*`；虽然 `backend/control.sh` 写了 `WEBAPI_RAINBOW_GROUP`，但 `backend/app/webapi/trpc_go.yaml:91` 实际读取的是 `${RAINBOW_GROUP}`。
- **Dev 代理顺序**（`frontend/vite.config.ts:164-214`）：`^/api/chathost/conversations/[^/]+/agent-preview/` 和 `^/api/ws` 必须排在 `/api` 之前；远端 HTTPS 网关默认 `keepBrowserHost=false` 防 SNI `EPROTO`；若配了 `VITE_RUNTIME_CDN_ORIGIN` 则反代 `/releases|/dev|/test1`。
- **线上/运行态观测关键字**：
  - 防沉迷追溯：`[HealthReport]`（脱敏 host+path + `minorScene`/`adultType`/`renewTime`，不含敏感值）
  - ChatHost 探针与故障注入：`GET /readyz`、`POST /api/chathost/debug-fault`（仅 GM/developer）
  - 伽利略聚合口径：`backend/biz/errcode/metric.go`（`success` / `biz_fail` / `timeout` / `exception`）
  - 云上日志/链路：原仓 `.cursor/skills/query-galileo/SKILL.md`、`.cursor/skills/query-db/SKILL.md`
  - 泳道分流：`frontend/nginx-k8s.conf` 按 `cookie_craft_lane` 转 `<lane>-frontend-svc`（`X-Craft-Lane-Hop: 1` 防环）；后端 `envchain` 按 `[自身env, TRPC_BASE_ENV]` 硬过滤。
