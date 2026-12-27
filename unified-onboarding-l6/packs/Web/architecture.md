# Craft Web · 全局架构拓扑与边界视图

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 依赖影响半径图：[generated/dep-graph.json](generated/dep-graph.json) · 跨仓联合对账：[../cross-repo-contracts.md](../cross-repo-contracts.md)

## 1. 系统上下文与运行时拓扑

```mermaid
flowchart LR
  subgraph Clients["终端与外壳"]
    FE["Web SPA (Vue 3 / Vite 7)\n主站 + /creator* + /ops"]
    IOS["iOS (WKWebView + MSDK)"]
    AND["Android (WebView + MSDK)"]
  end

  subgraph Edge["入口层"]
    NGX["nginx-k8s.conf\nCOOP/COEP + 泳道分流"]
    GW["app/gateway :8002 (公网) / :8003 (内网)\n鉴权 / routes / access_rules / WS Hub / previewproxy / dsproxy"]
  end

  subgraph Platform["Go 平台进程 (backend/app/*)"]
    MS["app/mainserver\n:8082 HTTP / :8083 内部tRPC / :8084 MainserverService"]
    CH["app/chathost :8093\n无状态 V2 Web Chat BFF + Scene"]
    AIGC["app/aigc :9300 (单副本)\nAigcService + 15 Pipeline Worker"]
    AUD["app/audit :9100\n/api/audit|platform|query|opsperm"]
    WEB["app/webapi :8890\n社区/作品/发现/评论/公告"]
    ING["app/ingame :9700 (按需)\n排行/云存档/联机房 + tbuspp"]
    IDIP["app/idip :9500\nIDIP 处罚指令 (独立验签)"]
    GS["app/gamestate :9800 (单副本/纯内存)\n游戏心跳与在线时长"]
  end

  subgraph External["跨仓 / 外部依赖"]
    FA["forge-agent (CodingAgent 仓)\nLLM 循环 / 上下文 / AGS 沙箱 / COS V2 CAS"]
    DS["backend/game/js-ds-shell\nInGame DSSDK + Colyseus (一局一进程)"]
    MYSQL[("MySQL (GORM)")]
    REDIS[("Redis\nStreams / 锁 / 路由 / WS Journal")]
    COS[("COS 对象存储\nV2 CAS + 静态预览")]
    ES[("Elasticsearch\n(失败降级)")]
    RB["七彩石 Rainbow\ncommon/app.yaml + aigc.yaml + gamemeta"]
    THIRD["ACE 审核 / 健康中控 G&M / Venus / HyAPI / SMS / TOF / 微信小游戏"]
  end

  FE & IOS & AND --> NGX --> GW
  GW --> MS & CH & AUD & WEB & ING & GS
  GW -->|"tRPC :8084 /api/res/*"| MS
  GW -->|"tRPC :9300"| AIGC
  GW -->|"307 HMAC票据 /api/agent-preview-sandbox/*"| FA
  GW -->|"加密票 /api/ds-proxy/{port}"| DS
  CH -->|"HMAC 委托 (3域)"| FA
  FA -->|"X-Forge-User-Id + InternalToken\n/internal/forge-toolbox/*"| MS
  FA -->|"tRPC :8083 Points/Moderation"| MS
  MS & CH & AIGC & AUD & WEB & ING & IDIP --> MYSQL & REDIS
  CH -->|"run:events:* / run:meta:*"| REDIS
  FA -->|"写 run:events:*"| REDIS
  MS & CH & FA & DS --> COS
  MS --> ES
  Platform --> RB
  Platform --> THIRD
```

## 2. 后端 11 个二进制入口（核验 `backend/control.sh:38-56` + 各 `backend/app/*/main.go`）

| 进程 | `serverkit.Run` | 监听端口 / 协议 | 角色定位与运行约束 | 规模 |
|---|---|---|---|---|
| `gateway` | 是 (`IsEntry: true`) | `:8002` HTTP (`http_no_protocol`)；`:8003` 内部 HTTP | 对外唯一入口：鉴权、OAuth/JWT/WOA、`routes`+`access_rules` 转发、WS Hub、`previewproxy`、`dsproxy`、`lane.Dispatch`；`:8003` 仅免凭据 `POST /api/auth/nickname/login` | 24.0k LOC |
| `mainserver` | 是 | `:8082` HTTP；`:8083` 内部 tRPC；`:8084` `MainserverService` tRPC | `/api/ms/*` 核心业务、`/internal/forge-toolbox/*`、`:8083` 由 `app/mainserver/internal/platformrpc`（仅注册组合根）挂载同级包 `pointrpc`/`moderationrpc`/`inspirationrpc` 三个内部 RPC、`MainserverService` AIGC 受理；起 17 个后台 worker/cron；启动强检 `SelfCheckInfringement` | 40.2k LOC |
| `chathost` | 是 | `:8093` HTTP/SSE | 无状态 V2 Web Chat BFF + Scene HTTP/SSE（全仓唯一启用 `routename` filter）；强依赖 Redis、`CheckContextSchema`、`ForgeClient`；起 4 个 `RunEnvironmentLeader`；`/readyz` 反映 draining | 26.5k LOC |
| `aigc` | **否**（手动注册 filter） | `:9300` `AigcService` tRPC | 15 条 pipeline worker、任务查询/润色/队列调试、`runPointRefundLoop` (10s)、`RunEffectJS3DFXWorker`；**必须单副本**（进程内模型池/限流锁） | 28.5k LOC |
| `audit` | 是 | `:9100` HTTP | `/api/audit/*`、`/api/platform/*`、`/api/query/*`、`/api/opsperm/*`；起 8 个定时任务（`point-grant` / `sms-batch` 仅非泳道运行） | 27.2k LOC |
| `webapi` | **否** | `:8890` HTTP | 社区/作品/发现/评论/公告/私信/荣誉；双配置源（「webapi/app.yaml」 + 「common/app.yaml」）、双 DB 引擎（`component/db` + `webapi/model`）；非隔离 E2E 起 8 个 cron | 86.7k LOC |
| `ingame` | 是（**按需，不随默认 `start`**） | `:9700` HTTP；`InGame.match.MatchNotification` (`tbuspp`/`tsf4g`) | 排行/云存档/联机房/社交邀请/数据统计；Client 调 5 个 `tbuspp` 服务；起 6+1 worker | 34.4k LOC |
| `idip` | 是 | `:9500` HTTP | 独立验签的 IDIP 处罚指令；同进程调 webapi `Admin*` 与 `PointService.AdminReset`（无 `identity`/`envchain` filter） | 4.4k LOC |
| `gamestate` | 是 (`NoDB`, `NoRedis`) | `:9800` HTTP | 纯内存 64 分片在线时长心跳与 C 端 GameLogin/GameLogout tlog；**必须单副本**；优雅退出 `SettleAll` | 1.4k LOC |
| `migrate` | **否**（一次性 Job） | `Noop` (`port: 0`) | 唯一合法 schema 迁移入口；`control.sh start/stop` 明确拒绝它 | 1.5k LOC |
| `ingamemigrate` | **否**（一次性 CLI） | `Noop` (`port: 0`) | 旧 MySQL `cloud_saves`/`leaderboards` 导入 InGame（`-app_id`/`-only`/`-dry_run`） | `app/ingame/ingamemigrate/` |

- **次要进程明细**（`idip` 50/25 连接池、`audit` cron 周期、`webapi` 8 个 cron 节奏、`ingame` 5 个 `tbuspp` 服务与 7 个 worker、`backend/component/ace/cache.go`）：见 [details/backend-services.md](details/backend-services.md) `[Script]`。
- **后端依赖图与影响半径（共 **223** 个后端 Go 包，`generated/dep-graph.json` `[Script]`）**：
  - **Fan-in Top 5 枢纽（高爆炸半径）**：`config`（87 包依赖）、`component/redis`（60）、`biz/service`（59）、`biz/models`（52）、`component/identity`（49）。
  - **Fan-out Top 5 枢纽**：`biz/service`（引 66 包）、`app/mainserver`（39）、`app/aigc/internal/service`（36）、`app/mainserver/internal/handler`（28）、`app/webapi/service`（25）。
  - **静态图实测分层破窗（5 处存量）**：`component/es → biz/{errcode,models}`、`component/hyapi → biz/errcode`、`component/sfx → biz/errcode`、`component/tgw → biz/models`（仅存量例外，禁新增）。
  - **新检出编译前置**：`backend/proto/inspiration` 仅入库 `backend/proto/inspiration/inspiration.proto` 未提交生成物，编译 `app/mainserver` 前须跑 `./control.sh build`（`gen_proto`）。

## 3. 后端 server filter 链顺序（核验各 `backend/app/*/trpc_go.yaml`）

- `gateway` (`:8002` / `:8003`): `recovery → galileo`（身份/日志在 HTTP 中间件）
- `mainserver` `:8082`: `requestid → recovery → identity → envchain → galileo → traceid`
- `mainserver` `:8083`: `recovery → requestid → envchain → galileo → traceid → internal_auth`
- `mainserver` `:8084`: `recovery → requestid → identity → envchain → galileo → errormap → categorygate → aceinput → traceid`
- `chathost` `:8093`: `requestid → recovery → routename → identity → envchain → galileo → traceid`（`routename` 必在 `galileo` 之前）
- `aigc` `:9300`: `recovery → requestid → identity → envchain → galileo → errormap → traceid`
- `audit` / `webapi`: `requestid → recovery → identity → envchain → galileo → traceid`
- `gamestate` `:9800`: `requestid → recovery → identity → galileo → traceid`（**无 `envchain`**，另开 `disable_trace_body: true`）
- `ingame` `:9700`: `requestid → recovery → identity → galileo → traceid`（`MatchNotification`: `recovery → galileo`）
- `idip` `:9500`: `requestid → recovery → galileo → traceid`

## 4. 前端单向分层与路由域（静态门禁 Check 8/9 强制）

```mermaid
flowchart LR
  V["views/ & creator/ & creatorCenter/ & ops/pages/"] --> C["components/ & features/"]
  C --> UI["ui/ (禁引 api/stores/services/router)"]
  C --> CP["composables/ (必为 use*.ts)"]
  C --> SV["services/"]
  C --> ST["stores/ (49 顶层文件 + chat/ + promo/)"]
  CP --> SV --> ST --> API["api/ & ops/api/"]
  API --> U["utils/ & constants/ & types/"]
```

- **构建与外置 CDN**：`frontend/vite.config.ts` — `three@0.182.0`（prod）与 `xlsx`（dev/build 均外置，规避 CVE-2023-30533）走 `VENDOR_CDN`；`manualChunks` 仅拆 `vendor-vue`；prod 启用 terser `drop_console: true` + `mangle.toplevel: true` + gzip/brotli；`appVersionPlugin` 注入 `<meta name="app-env|app-lane">` 占位符 `__APP_ENV__`/`__APP_LANE__`，由 `frontend/nginx-k8s.conf:161-162` `sub_filter` 替换。
- **主站路由域**（唯一路由表 `frontend/src/router/index.ts`）：
  - 公开/引导：`/`→`/chat`, `/login`, `/login/nickname`(仅 DEV), `/opensource`, `/client-auth*`, `/assistant`, `/school/:section?`, `/game`, `/playtest/:projectId`, `/ue-artifact-play/:gameId`；**注意** `/search` 与 `/author/:authorId` 标了 `meta.public: true` 但**不在 `GUEST_ALLOWED_ROUTES`**（游客仍会被拦截）。
  - 移动端 H5（`mobileOnly`）：`/m`, `/m/open-in-wechat`, `/m/play/:gameId`, `/m/playtest/:projectId`, `/m/creator-login-failed`, `/m/create`, `/m/projects`, `/m/studio/:conversationId`。
  - 创作工作区（`creator`）：`/chat/new`, `/chat/:conversationId`, `/my-projects`, `/resource-center`, `/my-resources`, `/skill-center`, `/my-skills`, `/tool-center`, `/tool-center/tool/:toolKey`, 5 条 `TOOL_ITEMS` 工具页 (`/tool-image|video|skill|tiled|pixel-fx-studio-2d`，由 `frontend/src/router/index.ts:265-271` **自动展开 `TOOL_ITEMS`** 派生 `tool-page-${tool.key}` 路由，新增内置工具只需登记 `TOOL_ITEMS` 而无需手改 `frontend/src/router/index.ts`), `/multiplayer-test/:conversationId`, `/ue-artifact-publish/:conversationId`。
  - 需登录无 `public`：`/infringement-report`, `/infringement-appeal`, `/messages`。
  - 创作者子站：`/creator/:projectId/*`（`frontend/src/creator/routes.ts`，6 子路由）；`/creator-center/*`（`frontend/src/creatorCenter/routes.ts`，17+ 子路由）。
  - 管理端：`/ops`（`frontend/src/ops/routes.ts` → `frontend/src/ops/OpsLayout.vue` → `frontend/src/ops/views/ConsoleView.vue`，内部 hash 导航驱动 5 组 **33 个** `OpsNavKey`，见 `frontend/src/ops/navigation.ts:12-77` 与 [details/frontend-ops-runtime.md](details/frontend-ops-runtime.md) `[Script]`）。
- **Vue 2/3 共存隔离**：`ops/components/RtxSelect` 封装 `@tencent/cros-ui@0.3.4`（内嵌 Element UI），由 `frontend/rtxSelectAliases.ts:19-116` 将 `element-ui`/`@tencent/cros-ui` 的裸 `vue` 导入定向至 `vue2`（Vue 2.7.16），PostCSS 加 `:where(.ops-rtx-select)` 隔离样式并将字体改名为 `ops-rtx-icons`；无内网源时回退虚拟模块 `[Read]`。

## 5. 周边端、工具链与非业务目录

| 目录 | 定位 | 运行/构建约束 |
|---|---|---|
| `ios/` | UIKit + WKWebView（iOS 16+ 竖屏），加载 `https://dev.craft.qq.com/m/`；`CraftMSDK.mm` + `ios/CraftBuddy/NativeAuthBridge.swift` (`craftAuth`) | 仅 macOS + Xcode；登录态仅存 Web Cookie，拒摄像头/麦克风/下载 |
| `android/` | Kotlin + 系统 WebView（minSdk 26 / targetSdk 36），`android/app/src/main/java/com/tencent/craftbuddy/MainActivity.kt` / `android/app/src/main/java/com/tencent/craftbuddy/MsdkAuth.kt` / `android/app/src/main/java/com/tencent/craftbuddy/CraftAuthBridge.kt` | JDK 17 + SDK 36，`android/scripts/build-apk.sh`；禁 `intent://`，证书错必取消 |
| 隔离说明 ·  `frontend-docs-page/` | 独立设计系统文档站（端口 5199，hash `#/`, `#/theme`, `#/icons`, `#/components`, `#/guide`） | 仅读复用 `frontend/src/ui/` 与 `variables.css`；产物清空覆盖 `docs/frontend-styles/` |
| `tools/fbx-tools/` | C++17 无 GPU/无 Blender：`sixview` / `gif` / `glb` | CMake Release + `ctest` + `tools/fbx-tools/tests/test_glb_parity.py` |
| `tools/js3dfx-cli/` | Node 粒子合成 CLI（`compose` / `index`），支持离线 `--catalog` | 镜像安装至 `/usr/local/lib/js3dfx-cli/` |
| `backend/game/js-ds-shell/` | Node >=22 + `@colyseus/core 0.17.49` + `dssdk-addon v1.18.100` | `npm test` / `npm run pack -- --out=<仓库外>` |
| `client/` | 本地配置/缓存/软链目录（`web-src -> frontend/src`） | 非源码目录 |

## 6. 主要外部与关键依赖

- **Go (`backend/go.mod`)**：`trpc-go v0.23.0`、`trpc-config-rainbow v0.6.2`、`trpc-naming-polaris/v3 v3.0.7`、`trpc-go-galileo v0.26.0`、`gorm v1.31.1`、`go-redis/redis/v8 v8.11.5`、`gorilla/{mux,websocket}`、`cos-go-sdk-v5`、`ags-go-sdk v0.1.5`、`tencentcloud-sdk-go/{ags,ess,sms}`、`go-elasticsearch/v8 v8.17.1`、`InGame/server-api`、`tbus2/goapi`、`tglog/v3/sdk-go`、`trpcprotocol/lightgame/forge_agent v1.1.15`、`go-sqlite3`（需 cgo/gcc）、`miniredis/v2`、`sqlmock`。
- **Proto 源码（5 个在用）**：`backend/proto/{aigc,inspiration,mainserver,moderation,points}/*.proto`（其中 `points`/`moderation`/`inspiration` 经 `tools/sync-internal-rpc.py` 同步到 CodingAgent）。盘上残留的 `chathost`/`chatv2`/`dsagent`/`dscenter`/`room`/`version` 为未受管旧生成物。
- **Frontend (`frontend/package.json`)**：`vue ^3.5.24`、`pinia ^3.0.4`、`vue-router ^4.6.4`、`element-plus ^2.13.2`、`axios ^1.13.2`、`three 0.182.0`、`monaco-editor 0.55.1`（CDN）、`xlsx 0.20.3`（CDN，`frontend/src/constants/vendorCdn.ts` `[Script]`）、`echarts ^6.0.0`、`@wangeditor/*`、`@zip.js/zip.js`、`jszip`、`@tencent/cros-ui 0.3.4`、`vue2@2.7.16`。
