# Craft Web · Gateway 与 Chathost 精确契约明细（无损附录）

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 确定性账本：[../generated/chathost-gateway-constants.json](../generated/chathost-gateway-constants.json)

## 1. Gateway 身份吊销与昵称登录 `[Script][Read]`

- **会话吊销边界**（`backend/app/gateway/internal/auth/middleware.go:269-301`）：
  - 仅 **`KindJWT`** 与 **`KindOAuth`** 参与 `iat < session_valid_after.Unix()` 会话吊销检查；其中活跃时间上报（`useractive.Touch`）**仅限 `KindJWT`**（`backend/app/gateway/internal/auth/middleware.go:292-295`，`KindOAuth` 不上报活跃时间）；
  - **`KindCLI`** 与 **`KindWOA`**（`smartGatewaySource`，`x-tai-identity` JWE）**不参与** `session_valid_after` 吊销检查与活跃上报。
- **昵称登录**（`backend/app/gateway/internal/auth/login_nickname.go:19-34`）：
  - 公网非 Dev（`!config.IsRainbowDev()`）：强制校验 `Authorization: Bearer {RobotLoginToken}`（`len(token) >= 32`，`subtle.ConstantTimeCompare` 常量时间比较，单头），且昵称必须以 **`idc_robot_`** 开头（长度大于前缀）。
  - 内部 `:8003` 端口（`backend/app/gateway/main.go:165-173`）：全环境免凭据允许任意昵称登录（依赖网络隔离不暴露公网）。

## 2. Gateway `previewproxy` 沙箱代理精确参数 `[Script][Read]`

- 票据（`backend/app/gateway/internal/previewproxy/ticket.go:13`）：域 `previewproxy-sandbox-ticket-v1:`，有效期 **4 小时**，签名密钥取 `jwtSecret`。
- 路由续期常量（`backend/app/gateway/internal/previewproxy/proxy.go:29-32`）：
  - `previewRouteTTL` = **`30 * time.Minute`**（30 分钟）
  - `touchTTLThrottle` = **`60 * time.Second`**（60 秒内存节流）
  - `maxTrackedTTLs` = **`4096`**（内存 tracked map 上限）
  - `ResponseHeaderTimeout` = **`60 * time.Second`**
- 响应头强制覆盖的 **完整 CSP**：
  - `sandbox allow-scripts allow-forms allow-modals allow-pointer-lock; base-uri 'none'; frame-ancestors 'self'`（同时删除 `Set-Cookie` / 原 CSP / 原 CORS，加 `Referrer-Policy: no-referrer`）
- SSRF 上游校验：`https` + 非 IP + 默认域名后缀白名单 **`".tencentags.com"`**。

## 3. Gateway 未成年人模式（M）`GetWorks` 放行条件 `[Script][Read]`

- 源码：`backend/app/gateway/internal/auth/minor_gate.go:37-97`
- 命中 M 闸门后，对 `POST /api/webapi/Work/GetWorks` 仅在同时满足以下条件时放行：
  1. 请求体大小 ≤ **`8 << 10`（8 KiB / 8192 B）**（`minorGateMaxBodyBytes`）；
  2. **`conversation_id != ""`** 且 **`search == ""`** 且 **`search_type == ""`**（防止后端排在前的 `search_type=author` 被借道拿作者列表）。
- 预读 body 后无论结果均通过 `io.MultiReader(bytes.NewReader(raw), original)` 还原 `r.Body`，保证下游完整再读。

## 4. Chathost 委托签名、输入契约与接口约束 `[Script][Read]`

- **HMAC 委托签名**：
  - 实际位置：`backend/component/agentserver/delegation.go:40-60`
  - 函数名：**`SignDelegation(key, domain, audience, claims, ttl)`**
  - 密钥要求：**`len(key) >= 32`**；`chathost` 仅做签名不验签（验签在 `forge-agent`）。
- **四段式 `TurnInput`**（`backend/app/chathost/internal/core/types.go:218-245` + `backend/app/chathost/internal/bff/turn_composer.go:103-253`）：
  - 字段：`Parts`、`Capabilities`、`Context`、`Action`
  - `runtime_logs` 上限：**≤ 4 MiB**
  - 文档后缀白名单（仅 UUID stem）：**`.md`、`.txt`、`.csv`、`.json`**
- **接口约束**（`backend/app/chathost/internal/transport/chat_http.go` + `backend/app/chathost/internal/bff/stream_usage.go`）：
  - `POST /api/chathost/cancel`：禁止传入 `reason="turn_timeout"`
  - `POST /api/chathost/context-command`：`operation_id` 必须通过 `uuid.Validate(in.OperationID) == nil` 且 **`len(in.OperationID) == 36`**（UUIDv4，36 字节）
  - `GET /api/chathost/usage`：仅允许 **`identity.RoleDeveloper`**（`developer`）角色访问（`backend/app/chathost/internal/bff/stream_usage.go:77`、`backend/app/chathost/internal/bff/stream_usage.go:140`，支持 `context_only=1`）
  - `GET /api/chathost/project-files/project_feature_version.json`：`const maxProjectFeatureVersionBytes = 64 << 10`（上限 **64 KiB**）
- **Redis Streams 与 Reaper 常量**（`backend/app/chathost/internal/core/stream_store.go:24-32` + `backend/app/chathost/internal/bff/stream_consumer.go:37-40`）：
  - `streamTTL = 24 * time.Hour`、`streamMaxLen = readAllEventsCap = 200000`、`finalizeLockTTL = 30 * time.Second`
  - Steer Lua 优先级：`{unknown=1, accepted=2, consumed=3, not_consumed=3}`
  - `sseHeartbeatInterval = 15s`、`runReaperInterval = 5s`、`maxOrphanedNoEventAge = 3m` (`stalled`)、`maxOrphanedRunAge = 6h` (`tooOld`)
- **`ProjectPreview`（静态 COS 307 重定向）精确顺序**（`backend/app/chathost/internal/transport/chat_http.go:435-532`）：
  1. 验同源 `Origin`（若带）→ `ReadableConversation`；
  2. 无 `rev_id` 时优先读 Redis `preview:route:{convID}` 的 `RevID` / `StaticBaseURL`；
  3. 校验 `ValidateSafePathToken(revID)`，设 `X-Content-Type-Options: nosniff` + `Cache-Control: no-store`；
  4. 若 `redisStaticBase` 非空且通过 `cos.IsAllowedPublicOriginURL(redisStaticBase, nil, false)`，直接 **307** 重定向；
  5. 否则查 DB 版本 `RepackCOS`（归属不符 404，空且 cooking 503，否则 404）→ **307** 至 `versionStaticBase` 或兜底拼 `StaticPreviewURL(conv.AppID, revID, rest)`（`AppendSafePreviewQuery` 过滤参数）。
