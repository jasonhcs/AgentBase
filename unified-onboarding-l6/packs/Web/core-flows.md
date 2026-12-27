# Craft Web · 7 条核心主链路导航卡

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 精确常数、白名单与次要细节见无损附录：[details/gateway-chathost-contracts.md](details/gateway-chathost-contracts.md) · [details/backend-services.md](details/backend-services.md) · [details/frontend-ops-runtime.md](details/frontend-ops-runtime.md)

---

## 链路 1：Web Chat 轮次提交 → `forge-agent` → Redis Stream → SSE 续传 → 幂等收尾

1. **前端统一分发**：`frontend/src/components/chat/LeftPanel.vue:390-438` (`dispatchOrQueue`)
   - `/` 指令（仅 `compact`/`clear`）：`executeContextCommand` (`frontend/src/components/chat/LeftPanel.vue:236-279`)，`sessionStorage` 持久化 `operationId` → `POST /api/chathost/context-command`。
   - Steer 模式：`frontend/src/composables/chat/useChatSteering.ts:74-174` 先入本地队列（`unknown`）并同步 `persistSteer()` → `POST /api/chathost/turns` `{ mode: 'steer' }` → `not_running` 归一 `not_consumed` 退回队首；`unknown` 按 5s 轮询 `session-state?include=steer`（最多 12 次）。
   - 空闲直发：`frontend/src/stores/chatStore.ts` (`runTask`) → `frontend/src/api/chat.ts:63-76` → `POST /api/chathost/turns` `{ mode: 'send' }`。
2. **BFF 装配（18 Chat + 17 Scene 路由）**：`backend/app/chathost/internal/transport/router.go:60-88`
   - 四段式 `TurnInput`（`backend/app/chathost/internal/core/types.go:218-245`）由 `backend/app/chathost/internal/bff/turn_composer.go:103-253` (`prepareTurnInput` + `archiveDocuments`) 装配：`Parts`（text/asset/doc）+ `Capabilities`（skills/expert_ids/expert_definition 按引擎裁剪）+ `Context`（runtime_logs ≤4MiB / orientation / pending_spec_edits / parameter_application）+ `Action`（directives / structured_input）。
3. **落盘先于发射**：`backend/app/chathost/internal/bff/chat_service.go:830-852`
   - `saveRunStart`（写 Redis `run:meta:` + DB `chat_host_run_usages`）→ `RegisterActiveRun` → 若 `qPCU>0 && Queue.Enabled` 则非阻塞返回并起 `dispatchQueuedRun`（`backend/app/chathost/internal/bff/model_queue.go:139-250`（区别于 `backend/component/chattask/model_queue.go`） Lua 抢槽），否则直调 `Forge.StartRun`。
4. **HMAC 委托（3 域，动态读 Rainbow 热更密钥）**：`backend/component/agentserver/delegation.go:40-60` + `backend/app/chathost/internal/core/forge_client.go:29-34`、`backend/app/chathost/internal/core/forge_client.go:110-357`
   - `forge-agent-web-run-v1.` (`X-Web-Run-Claim`)：`/internal/runs*`, `/internal/project-ops`, `/internal/context-commands`, `/internal/context-state`
   - `forge-agent-web-goal-v1.` (`X-Web-Goal-Claim`, TTL 45s, 强制 `body_sha256`)：`/forge_agent/api/goals*`
   - `forge-agent-web-usage-v1.` (`X-Web-Usage-Claim`, TTL 2m)：`GET forge_agent/internal/run-usage`
   - 无签名：`POST forge_agent/art-skills`、`POST forge_agent/getmodels`。
5. **SSE 续传与前端对账**：`GET /api/chathost/stream`（`Last-Event-ID` / `after_seq`）→ 前端 `frontend/src/api/stream.ts:52-153`（45s 空闲超时，指数退避重连 6 次；非 `x-craft-stream-resume: incremental` 时重置游标并 `onReplay`）+ `frontend/src/stores/chat/events.ts:468-660`。
6. **观察 / 幂等收尾 / 孤儿回收**：
   - `WatchRunToCompletion`（`backend/app/chathost/internal/bff/stream_consumer.go:711-769`）：消费 `run:events:{runID}`，每 60s 续约 `taskMgr` 与模型槽锁。
   - `FinalizeRun`（`backend/app/chathost/internal/bff/stream_consumer.go:404-622`）：`TryClaimRunFinalize`（30s Redis 锁）→ `ReadAllEvents`（触顶 200k 时补 `ReadLastEvents(16)`）→ 落 steer 回执与 `Msgs.Create` → 异步 `deliverNextPrompt` → 同步 `clear_root`/Goal 早失败暂停 → 更新 `RunUsage`/TLog/Metric → 释放模型槽与会话锁 → 发 WS `sending.stopped` → `UnregisterActiveRun` → `MarkRunFinalized` + Pub/Sub 通知。
   - `TestFinalizerRetriesUnreadableRedisState`（`backend/app/chathost/internal/bff/bff_test.go:1559-1626`）检查读取失败后的活动索引、消息与完成标志，恢复后手动回收，调度时限仍待实测。关联 `StreamStore`（`backend/app/chathost/internal/core/stream_store.go:46`）。
   - `RunActiveRunReaper`（`backend/app/chathost/internal/bff/stream_consumer.go:771-857`，`RunEnvironmentLeader` 每 5s 扫 `run:active:index`）：无活性租约且静默 ≥3m (`stalled`) 或总时长 ≥6h (`tooOld`) 触发 `timedOut=true` 收尾并异步 `Forge.CancelRun("orphan_timeout")`。
7. **取消与 Goal**：`backend/app/chathost/internal/bff/chat_queue_cancel.go:262-342` (Steer)、`backend/app/chathost/internal/bff/chat_queue_cancel.go:429-487` (Cancel，禁 `reason="turn_timeout"`)；`backend/app/chathost/internal/bff/chat_goal.go:39-234` + `backend/app/chathost/internal/bff/goal_dispatch.go:67-200`（Redis 就绪队列 `chathost:webgoal:ready:{env}`）。

---

## 链路 2：Gateway 鉴权、路由转发、WS `RoomJournal` 与 `previewproxy`

- **准入策略档位**（`backend/app/gateway/internal/auth/middleware.go:53-65`）：`PolicyUnset` (fail-closed 500) / `PolicyOptional` / `PolicyIdentityOnly` (`/me`) / `PolicyAccount` / `PolicyFull`（认证 + 禁用 + M/G 防沉迷）。
- **身份源优先级**（`backend/app/gateway/internal/auth/middleware.go:149-236`）：Runtime Session JWS（`game_runtime` / `external_cloud_preview`）→ `oauthBearerSource`（`cao_` 前缀不回退 Cookie）→ `cliKeySource` → `jwtBearerSource` → `jwtCookieSource` → `smartGatewaySource`（`x-tai-identity` JWE）；另有 `X-Admin-Token` (`KindAgent`) 与 `TempTokenGate` (`KindTicket`)（注：`.woa.com` 命中白名单补 `creator` 位于 `backend/app/gateway/internal/auth/middleware.go:305-312`，对任意已鉴权 `.woa.com` 请求生效，非 `smartGatewaySource` 专属）。
- **路由与封禁**：`backend/app/gateway/main.go:294-299` 空表 `Fatalf`；`AccessControl`（`backend/app/gateway/internal/auth/access.go:161-210`）未命中规则默认 `ImplicitAllow` 仅 `creator`；`FuncBan`（`backend/app/gateway/internal/auth/func_ban.go:29-72` 通用中间件，封禁路径规则由七彩石 `func_ban_rules` 驱动、不在 Go 代码中维护映射表）命则返回 **HTTP 200 + 90006**（Redis 异常 fail-open）；最外层 `lane.Dispatch`（`backend/app/gateway/main.go:316`）。
- **WS Hub & `RoomJournal(epoch, seq)`**：`backend/app/gateway/internal/ws/module.go:27-76` + `backend/component/websocket/room_journal.go:17-226`；仅本人或 `developer` 可读房间；Redis Hash `ws:room:{convID}:meta` + ZSet `:log`（保留 200 条、TTL 1h、内联补发上限 50 条），Lua 返回 `up_to_date` / `replay` / `snapshot`。
- **预览代理双通道**：
  - 动态 AGS 沙箱：`backend/app/gateway/internal/previewproxy/proxy.go:105-290` 签 4h HMAC 票据（`previewproxy-sandbox-ticket-v1:`，密钥 `jwtSecret`）307 至 `/api/agent-preview-sandbox/{ticket}/{rest}`；`SandboxHandler` 强覆不透明 `CSP: sandbox ...`、删 `Set-Cookie`/原 CSP/CORS、SSRF 仅放 `.tencentags.com`。
  - 静态 COS 预览：`backend/app/chathost/internal/transport/chat_http.go:435-532` (`ProjectPreview`) 读 `preview:route:{convID}` 或 DB `RepackCOS` 后 307 重定向至静态 COS URL。
- **8003 内部登录**：`backend/app/gateway/main.go:165-173` 全环境免凭据 `POST /api/auth/nickname/login`；公网 `backend/app/gateway/internal/auth/login_nickname.go:23-34` 在非 Dev 下强验 `RobotLoginToken` 且昵称须 `idc_robot_` 开头。

---

## 链路 3：V2 CAS 版本快照与 `/internal/forge-toolbox/*`

- **唯一写入口**：`forge-agent` → `mainserver` `POST /internal/forge-toolbox/version-commit`（`backend/app/mainserver/internal/module/clientagent/internal.go:21-108`：常量时间验 `Lightgameai-Internal-Token` 后删除该头，注入 `X-Forge-User-Id`）→ `backend/biz/service/version_commit.go:35-266` (`CommitForgeVersion`)。
- **事务核心**（`backend/biz/repository/version_repository.go:181-389`）：`lockParameterApplicationCommit` → 查 `ExplicitVersionID`（⚠️ 短路缺陷见 `hotspots-and-risks.md`）→ `agent_artifact_commits` `ON CONFLICT DO NOTHING` + `FOR UPDATE` → 锁 `conversations` 行（重验审核态、禁 `MCPUEArtifactOnly`、`ExpectedBaseVersionID` 不符返 `ErrSceneEditStaleBase`）→ `Unscoped MAX(version)+1`（撞键重试 3 次）→ 写联机/更新 `latest_version_id` → 提交。
- **三阶段收尾**（`backend/biz/service/version_commit.go:288-365` `finalizeVersionCreation`）：① 同步定态（资产引用、SPEC、资源引用、非 Agent 失效预览路由、V2 构建初态）→ ② 唯一首帧 WS 广播 → ③ 启动异步构建与 TLog。
- **编辑器白名单**（`backend/biz/service/version_edit_policy.go:52-239`、`backend/biz/service/version_edit_policy.go:352-478`）：解压 ≤32MiB、压缩 ≤16MiB（base64 编码后请求体上限）、单文件 ≤8MiB、≤256 文件；`VersionEditorUI` 与 `VersionEditorScene`（JS2D/JS3D 独立白名单）；编辑一律调 `snapshotClient.EditCommit`（`backend/biz/service/version_edit.go:118`、`backend/biz/service/version_edit.go:203-218`、`backend/biz/service/version_edit.go:544`）委托 `forge-agent` 产新快照，随后由 `mainserver` 收到响应后直接经 `s.repo.Create` 落库（不走 `POST /internal/forge-toolbox/version-commit`，后者仅是 `forge-agent` 主动提交版本写入口）。
- **前端协调**：`frontend/src/stores/versionStore.ts:547-582` (`advanceLatestVersion`) — `origin='local'` 严格**先** `markLocalVersion` 再调接口推头部。

---

## 链路 4：积分计费、FIFO 批次与规则引擎

- **Core 实现**：`backend/biz/service/{point_service,point_billing,point_forge,point_admin,point_grant_queue,point_rule_engine}.go`。
- **Chathost V2 模型扣费**：按调用直扣 `ForgeCharge`（`backend/biz/service/point_forge.go:26-110`）— `LockAccount` → `tx.DatabaseNow()` → `settle`（惰性清过期批次）→ 幂等键 `forge:call:sha256([appID,msgID,callID])` → 实扣 `min(points, available)`（不触发登录奖励）。无 `PreHold` 方法，旧 `point_holds` 仅留 `SettleHold`/`RefundHold`/`WriteOffHold`/`AdminReleaseHold`/`AdminSettleHold`。
- **批次 FIFO 与原路退款**：`deductFIFO`（`backend/biz/service/point_service.go:682-720`）按 `expires_at IS NULL, expires_at, id` 扣减（永久最后），记 `point_lot_allocations`；`refundToLots`（`backend/biz/service/point_service.go:722-752`）按分配原路退回（已过期批次回填后仍不可用）。
- **收费 AIGC 消费/退款**：`Consume`/`RetryConsume`（`backend/biz/service/point_billing.go:368-455`），幂等键 `aigc:consume:{source_type}:{source_id}:{attempt}` / `aigc:refund:{consume_entry_id}`；⚠️ 与直调 `Refund`/`RefundConsume` 存在 AB-BA 锁序反转（见 `hotspots-and-risks.md`）。
- **登录奖励触发点**：**不在网关登录时触发**！只在 creator 本人调 `Balance`/`Consume`/`RetryConsume` 时经 `settleWithLoginReward`（`backend/biz/service/point_grant_ops.go:27-89`）写 `login_days` 与行为事件。
- **规则引擎 & 批量发放**：`PointRuleEngine`（`backend/biz/service/point_rule_engine.go:228-626`，30s 本地缓存）；`backend/biz/service/point_grant_queue.go:68-145` 每组 200 人、10 分钟截止时间落库（锁序 `point_grant_batch_users → users → point_accounts → point_lots`）。

---

## 链路 5：AIGC 管线受理、泳道接管与违规冷却

- **受理（多副本 `mainserver`）**：`backend/biz/aigcsubmit/queue_service.go:99-135` → Redis 准入锁 `lock:aigc:admit:[{env}:]{queue}`（`backend/biz/aigcsubmit/admission_lock.go:36-75`，TTL 10s，异常 fail-open）→ `CountQueuePending` → 同 tx 建任务 + 扣费；15 条静态 pipeline 见 `backend/biz/queuecatalog/catalog.go:50-66`。
- **执行（单副本 `app/aigc`）**：进程内模型池 `backend/app/aigc/internal/modelclient/pool.go` 与 `backend/app/aigc/internal/queue/scheduler_limits.go:19-35`；按 `aigc_env` 分区领取（`backend/biz/models/aigc_env.go:13-31`，泳道开启且 `env_name` 空则拒启动）；基线每分钟 `backend/app/aigc/internal/queue/env_takeover.go:29-113` 接管失联 ≥3m 或 `aigc_env IS NULL` 的任务。
- **退款与违规冷却**：`backend/app/aigc/main.go:126-142` 每 10s（8s 锁）扫 `RefundFailedAIGC(100)` 与 `violations.RefundPending(100)`；`backend/biz/service/aigc_output_violation_service.go:157-247` 按 `result_key` 去重，在冷却行锁内累计达阈值设整分 `CooldownUntil`；`CheckGenerationAllowed` 只拦新发起，不拦已受理续跑。
- **辅助模型**：`backend/biz/service/aigc_client_resolver.go:28-151` 直连 HyAPI（`hy_text_generate` / `hy_prompt_revise` / `hy_vision_describe`），不占 worker 池。

---

## 链路 6：防沉迷 / 未成年人模式（`410dab617` & `f44b8b9f4`）与 `gamestate`

- **双独立 Profile**：`HealthProfileGame` (G, `health_system`) 与 `HealthProfileMinor` (M, `minor_health_system`)；策略配置 `play_report_strategy` / `minor_report_strategy`（`legacy` / `user_session`，默认 `legacy`），`site_keepalive_seconds` 默认 45s，`play_session_timeout_seconds` 默认 90s，`report_interval_seconds` 默认 300s（上限 600s）（`backend/config/config_auth_gateway.go:255-306`）。
- **入口**：`mainserver` `/api/ms/health/*` & `/api/ms/minor/*`（`backend/app/mainserver/internal/module/health/module.go:30-48`）；30s cron `StartPlaySessionSweepCron`（25s 锁 `play_session_sweep:lock`）；`gateway` `PolicyFull` 拦 M（豁免移动 UA）与 G 原生壳。
- **G 用户级会话**（`backend/biz/service/play_user_session.go`）：并发进入未超时走 `attachSub` 不重跑 `judgeLogin`/`11`；锁 token + Lua 释放，TTL `max(15s, 3*timeout_ms+2s)`，进入等锁 `max(1s, 2*timeout_ms+1s)`；活跃子会话时间区间排序合并去重（多标签只计一次）；`12` 判决失败不扣 `PendingSec` 推 60s 重试（⚠️ 首次 `11` 失败仍按 300s，`backend/biz/service/play_user_session.go:403`；`judgeLogin` 丢 `Instructions`，见 `hotspots-and-risks.md`）。
- **宵禁策略（22:00–6:00）**：`frontend/src/stores/minorModeStore.ts:203-248` 命中 `adult_curfew` 或 `minorScene=nightLimit` 禁止续期；`frontend/src/components/minor/MinorModeGate.vue:83-140` 对 `adult_enabled` 给「关闭未成年人模式」+「我知道了」，未成年仅「我知道了」登出。
- **`gamestate`（独立）**：`app/gamestate/internal/session/{store,handler}.go`，纯内存 64 分片 + HMAC `state`；超时原因 7、异副本 `prev.LHB > e.lastHB` 原因 9、跨北京时间零点原因 8；HTTP 恒 200 + `data.result`。

---

## 链路 7：前端启动、鉴权门禁、WS 协同与跨源 iframe 桥

- **路由守卫**（`frontend/src/router/index.ts:378-578`）：`navigationId` 防竞态 → 一次性 `#mpticket`/`#wxcode` 换票（创作者小程序须本次换票成功）→ 桌/移双向分流 → 非 `GUEST_ALLOWED_ROUTES` 调 `auth.checkAuth()`（负结果不缓存，`frontend/src/stores/authStore.ts:296-331`）→ `projectEditor` 验 `getConversation` → `setThemeActiveRoute` 换肤。
- **HTTP 401/403 门禁**（`frontend/src/api/http.ts:222-434`）：401 吊销触发 `forceLogout`，普通 401 reject 带 `handledByAuthGate=true` 的 `ApiError`；403 `10112`/`10121` 分别触发 G/M 硬闸门并挂起 Promise（游玩页 `minorExempt` 豁免 `10121`）；`50403` 仅 Axios 触发旧资产升级。
- **WS 协同**（`frontend/src/api/wsClient.ts` + `frontend/src/stores/conversationStore.ts:140-196` + `frontend/src/composables/boot/useAppWsAndStartupBoot.ts:99-265`）：`openRoom` 单次 `/snapshot` 原子注水后再 `wsClient.setRoom`；`(epoch, seq)` 缺口内部调 `requestRoomResync()`；切号 `watch(..., { flush: 'sync' })` 同步销毁旧 WS。
- **预览同源改写 & 工具桥**：`frontend/src/utils/url.ts:195-201` (`toSameOriginRuntimeUrl`) 仅 DEV + IPv4/IPv6 + 非受保护编辑器路径下换 origin；`frontend/src/utils/craftHostBridge.ts:98-179` + `frontend/public/tool-bridge/craft-fill-host.js:60-80` 严格校验 `!destroyed && event.source === source && event.origin === ctx.editorOrigin` + `epoch++`。
