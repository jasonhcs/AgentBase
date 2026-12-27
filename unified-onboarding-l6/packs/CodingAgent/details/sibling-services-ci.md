# CodingAgent · 8 个兄弟服务、CI/CD、脚本与 `ue-tools` 明细（无损附录）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 确定性账本：[../generated/services-ci-inventory.json](../generated/services-ci-inventory.json)

## 1. 全部 8 个兄弟服务详细档案 `[Script][Read]`

| 服务名 | 定位与核心组成 | 栈 / Go 版本 | 入口与端口 | 七彩石 / 存储 / 关键约束 |
|---|---|---|---|---|
| **`auto-evolve-new`** | 进化闭环平台（Temporal 编排 + MySQL，含 `game-loop`，`src/goal/` 已标明迁往 `forge-agent`） | TS / Node `>=22` / Fastify 5.12 / Temporalio 1.23 / MySQL2 / React 19 / TDesign / Vite 8 / Playwright 1.63 | `servers/auto-evolve-new/src/boot/start-api.ts`；API 默认 **`3000`**（文档误写 3100）+ 3 workers (`workflow`/`integration`/`evaluation`)；Temporal 默认 `9.135.61.131:7233` / ns `auto-evolve`（本地脚本 `auto-evolve-dev`） | group `autoevolve`；缺 memory 配置拒建 agent-loop run（fail-closed） |
| **`auto-evolve`** | 老版审计驱动闭环改代码引擎（Age-Eval + Cursor/DSH + GDP 热更；待迁 `auto-evolve-new`） | TS / Node `>=22.19` / Fastify 4.28 / Kysely / MySQL2 / React 18 / Vite 5 | `servers/auto-evolve/server/src/index.ts`；默认 **`8080`**（先 `initGalileo` 再动态 import） | group `autoevolve`；CI `servers/auto-evolve/ci/pipeline.yml` 用 **`golang:1.21`**（低于 `forge-agent/go.mod` `1.24.1`）且引个人密钥仓 `ralychen/forge-agent-secrets` |
| **`sre-dashboard`** | 分支绑定与选版发布面板 + OpenAPI | TS / Node `>=20` / Fastify 4.28 / Kysely / React 18 | `servers/sre-dashboard/server/src/index.ts:17-22`；本地 **`8191`** / 容器 `8080` | group `sredashboard`；⚠️ `buildDegradedServer` 按值传 `bootError.message`，失败后 `/health` 503 永显 `"starting: loading rainbow config"` |
| **`token-usage-dashboard`** | 跨 5 来源（agentserver/ForgeAgent/策划/wecom-bot/AIGC）Token 用量成本面板（5min 拉取 + `/api/usage/verify`） | TS / Node `>=20` / Fastify 4.28 / Kysely / Recharts | `servers/token-usage-dashboard/server/src/index.ts:25`；默认 **`8090`** | group `tokenusagedashboard`；⚠️ 先 `await loadConfig()` 再 `app.listen()`（与注释防阻塞相反）；wecom-bot/AIGC 尚未接入 |
| **`wecom-bot`** | 企微智能机器人 WS 长连接（流式回复 + AES-256-CBC 媒体解密 + 4 套只读运维后端：Langfuse/`idc_data_mcp`/Galileo MCP/`idc_direct` + `logic/report` `/d/{id}`） | Go **`1.25.8`** / `trpc-go v0.23.0` / `trpc-agent-go v1.10.0` | `servers/wecom-bot/main.go`；HTTP **`8080`**；连 `wss://openws.work.weixin.qq.com`（**单实例**，多连互踢） | group `wecom_bot` / key `app`；⚠️ **`wecom-assist-bot`（63,290,600 B ≈ 60.4 MiB 未 strip ELF）已入库** |
| **`doc-sync`** | 每日/手动拉 `master` → 扫 `forge-agent` → LLM 生成文档 → IWIKI SSE MCP 增量 upsert | Go **`1.24.1`** / `trpc-go v0.23.0` / `trpc-mcp-go v0.0.10` | `servers/doc-sync/main.go`（支持 `-once`）；HTTP **`8080`**（`POST /doc_sync/sync` / `GET /doc_sync/status`） | group `docsync` / key `conf`；`timeout: 0`（无 HTTP 超时上限） |
| **`temporal`** | 自建 Temporal 集群镜像与 K8s 清单（双 PG 持久化） | Temporal Server **`1.31.2`** + UI **`2.49.1`** + Admin `1.31.2` + `postgres12` | gRPC **`7233`**（2 副本，含 `7243/7234/7235/7239/9090`），UI **`8080`**（1 副本，**无鉴权**） | **`NUM_HISTORY_SHARDS=512`**（不可逆）；七彩石 `autoevolve/temporal` |
| **`memory`** | 共享 TencentDB Agent Memory 运行镜像（Standalone SQLite） | Docker + Python (`servers/memory/deploy/embedding_server.py`/`servers/memory/deploy/migrate_tenant.py`) | Core **`8420`**（`/health`）+ Hub **`8125`** | 挂 CFS `/data/memory/ten_agent_memory`，`replicas: 1`；不走七彩石，纯 env（`TDAI_PROMPT_MODE=chat\|code` 必填） |

## 2. CI/CD、Makefile 与辅助脚本明细 `[Script][Read]`

- **根 `Makefile`（12 目标）**：`dev`, `dev2`, `devspace`, `align`, `build`, `build-linux`, `sync`, `upload-context`, `hotreload`, `run`, `help`, `ensure-go`（遗漏 `servers/forge-agent/Makefile` 的兼容目标 `ensure-gosum`）。
- **`.ci/templates/bcs.yaml`**（`V11(P11.T11.10)`）：
  - 关联仓 ID：父仓 `zdDVw`、`team_agent_context` `N1KE0`、`team_agent_context_sdk` `N1jaM`、helm `60AwO`。
  - 参数：`CHART_VERSION_BASE="0.1"`、`HELM_TIMEOUT=6m`、`SKIP_WAIT=true`、构建镜像 `mirrors.tencent.com/wxup/docker:1.3`、mutex 队列 `5` / 超时 `20m`、`queue-timeout-minutes: 10`。
  - Stage 链：`Build → Diff → Check-in(条件) → Upgrade(job_upgrade_1/2)`。
  - 环境配置：`.ci/devidc_testidc.yaml` 开 cron `0 8,12,18 * * *`（`TEST_DEPLOY_TARGET=testidc`）；`.ci/prodqq.yaml`/`.ci/prodwoa.yaml` 强制 `REQUIRE_CHECKIN=true`。
  - 风险：变量/密钥（`REGISTRY_PASSWORD`/`KUBECONFIG_DATA`）直接内插单引号 bash 字符串。
- **`.ci/scripts/`**：
  - `.ci/scripts/lib.sh`：`image_exists()` 对 token 失败/401/5xx 一律输出 `false`（fail-open 重编）。
  - `.ci/scripts/prepare-context.sh`：校验子仓 `PROBE_MARKER.txt` 后 `git archive` 解压替换，但失败/成功都不清理 `mktemp -d` `$stage` 目录（`/tmp` 泄漏）。
  - `.ci/scripts/prepare.sh`：`TAG="${COMMIT_SHA:0:9}"`、`IMAGE_REPOSITORY="wxup/forgeagent"`；短前缀匹配 `"${COMMIT_SHA}" != "${WANT_SHA}"*`。
- **`scripts/run_forge_agent.sh` vs `.ps1`**：
  - `.sh` 默认 4 端口 `18000/18001/18002/18003`，优雅 `SIGTERM → 15s → SIGKILL`；`sed -i.bak` 未转义特殊字符；`logs/forge-agent.log` 无轮转。
  - `.ps1` 直接 `Stop-Process -Force` 无 SIGTERM（等 5s），且强依赖不存在的 「packages/agent-cli/scripts/build-local.mjs」（必崩溃）；两者均声明 `PLAYWRIGHT_VERSION=1.60.0` 并误称需与 `deploy/docker/*` 一致（实际零出现）。
- **`servers/forge-agent/Makefile`**：本机构建输出 `forgeagent`（无下划线）与 `LINUX_BIN=forge_agent` 不一致；`zip=$$(mktemp).zip` 泄漏空临时文件。
- **`packages/ue-tools/`**：`@tencent/craft-ue-tools 1.1.0`（3 个 `contextAdapters`：`packages/ue-tools/blender-cook-assets.cjs`/`packages/ue-tools/scene-process-lock.cjs`/`packages/ue-tools/ue-asset-references.cjs`），仅在 `subagentRuntime: "event-v1"` 且无 `webRunClaim` 时绑定；当前 `master` 有 **8 条链接断链**。
