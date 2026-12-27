# Craft Web · 前端、Ops 与构建运行时明细（无损附录）

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 确定性账本：[../generated/frontend-inventory.json](../generated/frontend-inventory.json)

## 1. HTTP `mustSettle` 列表与防冻死设计 `[Script][Read]`

- 源码：`frontend/src/api/http.ts:320-336`
- `runAuthHooks` 中以下 6 类接口遇 `401` 必须正常 `reject`（不可被全局登录门禁挂起）：
  1. `API_ENDPOINTS.AUTH_ME`（`/me` 探针：挂起会导致 `await` 永不返回）
  2. `API_ENDPOINTS.AUTH_OAUTH_CONSENT`
  3. `API_ENDPOINTS.AUTH_MSDK_LOGIN`
  4. `isMiniProgramLoginEndpoint(config?.url)`（小程序登录）
  5. `API_ENDPOINTS.AUTH_LOGOUT`（登出不能被自己的 401 挂起）
  6. `isGameMetaRequest(config)`（`gamemeta` 是全局配置根依赖：挂起会冻死 `file-hashes` 的 inflight pending 锁死所有 slice）

## 2. 聊天指令、队列、草稿、SSE 与 WS 精确常数 `[Script][Read]`

- **`/` 上下文指令**（`frontend/src/utils/chatContextCommand.ts:1-14`）：
  - 仅支持 **`compact`** 与 **`clear`**（精确匹配 `^\/(compact|clear)$`）。
  - `frontend/src/components/chat/LeftPanel.vue:236-279` 用 `sessionStorage['craft:context-command:' + JSON.stringify([user,id,command])]` 持久化 `operationId` 提交 `POST /api/chathost/context-command`；仅成功或 `data.new_operation_required` 时清除。
- **消息排队与本地存储**（`frontend/src/composables/chat/useMessageQueue.ts:7`、`frontend/src/api/chatQueue.ts:8-11`、`frontend/src/utils/chatLocalStore.ts:6-9`）：
  - `useMessageQueue`: `MAX_SIZE = 20`（执行列表与待办列表各上限 **20** 条；1s 防抖落盘 + `pagehide` / `visibilitychange(hidden)` 冲刷）。
  - `frontend/src/api/chatQueue.ts`: 前缀 `chat_queue_cache:<userId|anon>`（按用户隔离）、`QUEUE_MAX_ENTRIES = 30`（最多 **30** 个会话）、`QUEUE_MAX_AGE_MS = 7d`（**7 天**过期）、`QUEUE_LOG_BUDGET_BYTES = 128 KiB`（**128 * 1024**）。
  - `frontend/src/utils/chatLocalStore.ts`: `DRAFT_STORAGE_KEY = 'chat_draft_cache'`（⚠️ 未按 `userId` 隔离）、24h 过期、最多 50 条、`runtime_log` 上限 32 KiB。
- **SSE 续流**（`frontend/src/api/stream.ts:71-72`、`frontend/src/api/stream.ts:110`）：
  - 默认读空闲超时 `readIdleTimeoutMs ?? 45_000`（**45 秒**）
  - 最大自动重连次数：**`6`** 次
  - 指数退避公式：**`Math.min(500 * 2 ** attempt, 10_000)`**（**500ms – 10s**）
  - 非 `x-craft-stream-resume: incremental` 时重置游标并调用 `onReplay` 清空占位。
- **WebSocket 客户端**（`frontend/src/api/wsClient.ts:14`、`frontend/src/api/wsClient.ts:19`、`frontend/src/api/wsClient.ts:240-270`）：
  - `WS_MAX_RETRIES = 10`（固定 2s 间隔）
  - `FOCUS_HEARTBEAT_INTERVAL_MS = 5000`（**5 秒**，仅可见页发 `focus.heartbeat`）
  - `(epoch, seq)` 缺口内部调用 `requestRoomResync()` 重发 `room.switch`（**无 `onRoomGap`**）。

## 3. `toSameOriginRuntimeUrl` 精确 4 个改写条件 `[Script][Read]`

- 源码：`frontend/src/utils/url.ts:195-201`（同时满足才将 origin 改为 `location.origin`，不增删 path 段）：
  1. `import.meta.env.DEV`（仅开发环境）
  2. `RUNTIME_CDN_ORIGIN` 非空且 **`url.startsWith(RUNTIME_CDN_ORIGIN)`**（匹配 `VITE_RUNTIME_CDN_ORIGIN`）
  3. `!runtimePath.startsWith('/api/ms/tool-editor/runtime/')`（非受保护编辑器路径）
  4. `isIpHostname(location.hostname)`（仅 IPv4/IPv6 字面量，`localhost` 等域名原样返回）

## 4. 路由 `GUEST_ALLOWED_ROUTES` 与 `meta.public` 差集 `[Script]`

- `GUEST_ALLOWED_ROUTES`（`frontend/src/router/index.ts:83-97`，共 **13** 项）：`home`, `school`, `assistant-chat`, `nickname-login`, `opensource`, `client-auth`, `client-auth-device`, `m-open-in-wechat`, `m-play`, `ue-artifact-play`, `m-playtest`, `project-playtest`, `m`。
- 标了 `meta.public: true` 但**不在** `GUEST_ALLOWED_ROUTES` 内的路由（脚本自动差集）：`author`、`search`、`game-view`（另有 `creator-miniprogram-login-failed` 在守卫提前放行）。

## 5. Ops 管理端（`frontend/src/ops/navigation.ts`、`frontend/src/ops/api/http.ts`、`frontend/rtxSelectAliases.ts`） `[Script][Read]`

- **`OPS_NAV_GROUPS`**（`frontend/src/ops/navigation.ts:12-77`）：共 **5 组、合计 33 个 `OpsNavKey`**：
  - `resources`（资源查询与管理，**6**）：`query-chat`, `query-aigc`, `query-points`, `resource`, `skill`, `tool-editor`
  - `users`（用户管理，**4**）：`platform-users`, `platform-access`, `platform-invites`, `platform-points`
  - `games`（游戏管理，**6**）：`gameshare`, `platform-multiplayer`, `waterfall`, `game-rec`, `qq-hall-config`, `qq-publish-review`
  - `content`（内容运营，**14**）：`web-home`, `recommend-config`, `recommend-config-miniprogram`, `announcement`, `competition`, `activity-config`, `assistant-reports`, `notification`, `questionnaires`, `platform-kol-share`, `mail-send`, `sms-send`, `school-content`, `creator-agreement`
  - `other`（其它，**3**）：`dashboard`, `operation-logs`, `admin-permissions`
- **鉴权注入机制**（`frontend/src/ops/api/http.ts` + `frontend/src/ops/OpsLayout.vue:18-21`、`frontend/src/ops/OpsLayout.vue:57-59`）：`frontend/src/ops/api/http.ts` 零 `stores/` / `composables/` 依赖，通过 **`setAuthStateReader`** 由 `frontend/src/ops/OpsLayout.vue` 同步注入 `() => ({ isAuthenticated, can })`，并于 `onUnmounted` 置 `null`。
- **`RtxSelect` 字体与样式隔离**（`frontend/rtxSelectAliases.ts`）：除只改写 `element-ui`/`@tencent/cros-ui` 的裸 `vue` 导入至 `vue2`（Vue 2.7.16）与 PostCSS 添加 `:where(.ops-rtx-select)` 前缀外，还将图标字体 `element-icons` 重命名为 **`ops-rtx-icons`**，组件内浅拷贝 `options` 隔离 Vue 2 `__ob__`。

## 6. 跨源工具桥、CDN 外置版本与 Vite 构建参数 `[Script][Read]`

- **工具页跨源桥接**（`frontend/src/utils/craftHostBridge.ts:98-179` + `frontend/public/tool-bridge/craft-fill-host.js:60-80`）：
  - 暴露在宿主全局对象 **`window.__craftHost`**（含 `readSpec`, `openPanel`, `fill`, `fillSameTab`）。
  - 三重校验：`!destroyed && event.source === source && event.origin === ctx.editorOrigin`，并叠加递增 `epoch++`。
- **`frontend/src/constants/vendorCdn.ts:15-17` 外置依赖精确版本**：
  - `VENDOR_THREE_VERSION` = **`0.182.0`**（prod external）
  - `VENDOR_MONACO_VERSION` = **`0.55.1`**（CDN）
  - `VENDOR_XLSX_VERSION` = **`0.20.3`**（dev/build 双 external，规避 **CVE-2023-30533**）
- **`frontend/vite.config.ts`**：build 强跑 `scripts/sync-wechat-shim.mjs --check`；prod terser `maxWorkers: 1`、`drop_console: true`、`mangle.toplevel: true`；dev 代理中 `^/api/chathost/conversations/[^/]+/agent-preview/` 与 `^/api/ws` 排在 `/api` 前。
