# CodingAgent · 核心主链路导航卡（V3）

> `last_verified_commit`: `d02804e7c7ee8c5b46cfb033d7bd811efe952b7f`  
> 无损细节附录：[details/forge-api-orchestration.md](details/forge-api-orchestration.md) · [details/forge-runtime-sandbox-infra.md](details/forge-runtime-sandbox-infra.md) · [details/forge-bootstrap-config-ddl.md](details/forge-bootstrap-config-ddl.md)

## 链路 1：Web V2 Run 受理、Steer、Cancel 与终态收敛

1. **入口与 5 个 HMAC 委托域**（`api/internal/webauth/webauth.go:24-128`，`MinKeyBytes=32`，`MaxClaimBytes=4096`）：
   - `POST /forge_agent/internal/runs`（202）等走 `X-Web-Run-Claim`（`forge-agent-web-run-v1.`，`300s`）；另 4 域（`goal`/`usage`/`publish-review`/legacy `debug-fault`）见 [details/forge-api-orchestration.md](details/forge-api-orchestration.md)。
2. **`StartRun → executeRun`**（`orchestration/webv2/orchestrator.go:234-583`）：
   - 先校验 `draining`/必填字段/重试策略/会话预检，加锁检 `MaxConcurrentRuns`（默认 **`200`**），对 `run:active:{<runID>}` 原子 `SETNX="running"`（TTL `90s`），检查前置 `run:cancel:<runID>` 后异步起 `executeRun`。
   - 运行中订阅 PubSub `run:ctrl:<runID>`（配 `2s` 取消轮询兜底），每 **`30s`** 同时续租 `run:active:{<runID>}` 与 AGS 租约（`RenewIfDue`）；结束必发终态 `EventMessageEnd`（4 次退避重试 `[0, 100ms, 300ms, 600ms]`），清 `run:active` 并向 `run:ctrl:<runID>` 发布 **`"done"`**。
3. **跨 Pod `SteerRun` 与防吞指令**（`stream_bus.go:100-125`、`steer_tracker.go:83-270`）：
   - `PushInboxChecked` 经同槽 `{runID}` Lua `pushInboxLua` 原子检 `run:active=="running"` + `SISMEMBER/SADD` 去重 + `RPUSH`（`24h` TTL）并发 `steer`；新增技能经 SHA-256 只读挂 `/opt/user-skills/` 调 `engine.Steer`。
   - 终态前 `sealIfDrained()` 置 `steerSealed=true` 并 `MarkRunSealed` 将 `run:active` 改为 **`"sealed"`**：此后晚到 `SteerRun` 返回 `status: "not_running"`，队列未消费项回发 `user_input`（`status: "not_consumed"`）。
4. **跨 Pod `CancelRunStatus` 与收敛判定**（`orchestrator.go:362-395`、`api/webv2/handler.go:152-170`）：
   - 本地取消 + 写 Redis `run:cancel:<runID>`（`5m`）+ PubSub `run:ctrl:<runID>` 发 `"cancel"`；HTTP handler 在 `Found==true` 时以 `cancelConvergeWait = 3s` 调 **`orch.WaitRun`**，等待 `run:ctrl:<runID>` 的 **`"done"`** 信号（配 `1s` 兜底轮询 `run:active` 消失，**区别于 ChatHost 的 `WaitRunFinalized`**）。
5. **沙箱回调白名单**：沙箱内中继 `ags_platform_relay.mjs`（`127.0.0.1:0`、`256KiB` 块、`32` 并发、常量时间检 `X-Platform-Run-Key`）→ `platform_proxy.go`（**9 禁头 + `x-artifact-*` + 8 转发路由 + 1 本地 `/fab/permission`**，禁重定向，默认 `30s`/上限 `3600000ms`）→ `mainserver /internal/forge-toolbox/*`。

## 链路 2：AGS 沙箱复用、降级暂停、Dev Preview 与快照提交

- **复用、失效与 `/pause` 降级**（`ags_executor.go:305-486,688-730`）：本地缓存上限 `agsDefaultMaxLocalSessions = 256`（优先驱逐 paused LRU），锁序 `sessionLocks[sid].mu → a.mu → sess.mu`。`reconcileExistingSession` 严格核验租户隔离与脏会话：跨租户 `AppID`/`UserID` 不符时直接返回 **`ErrPermissionDenied`**（`:311-324`，**绝不销毁或重建他人沙箱**）；仅当 `dirty == true` 或 `HeadSnapshotID` 不匹配时才 CAS 删记录+删远端重建（`:366-371`）；复用后恢复 paused、保 `/workspace` 为 `user:user`、`/workspace/.agents` 为 root 只读并建 `node_modules`/`project` 软链。若 AGS 服务端不支持 `/pause`，`AGSExecutor.Pause`（`:688`，注意真实方法名为 `Pause` 而非 `PauseSession`）降级将沙箱超时缩短为 **`min(agsTimeout, 120)s`** 快速释放。
- **Dev Preview 防半成品与 Turn 后三态流转**（`ags_preview.go:22-290`、`orchestration/webv2/preview.go:157-241`）：Python `ThreadingHTTPServer` 监听 `18080` 服务 `/tmp/craft_preview_live/current`；`vite build` 先输出至 `/workspace/dist`，由 `sampleRemotePreviewTargetAndCheckpoint` 必要时校验 `dist/.lgb-preview-ready.json`（`:61,234-241`），通过后再由 `syncPreviewLiveSnapshot` 将 `dist` 用 `cp -a` 拷贝至新的不可变 `snap-N`（`previewMaxSnapshots=2`）并立即原子 **`mv -Tf`** 切换 `current`（`:65,208-209`；网关探活 HTTP 500 含 `"310508"` 标永久不可达）。Turn 结束：① `dirty==true` 关沙箱清路由；② `AutoPause`（`preview_idle_minutes<=0`）立即暂停；③ 否则挂空闲定时（默认 **`5m`**），到期在 **`90s`** 内构建上传 COS `preview/<appID>/<revID>`、Lua CAS（最多 8 次）切 `preview:route:<convID>` 为 `static_cos` 再暂停。
- **快照提交与差异判定**（`ags_snapshot_build.go:113-209`、`gates_archive.go:53-68`）：打包 `/workspace` 过滤 `syncIgnoredDirNames`（`node_modules`/`dist`/`.git`/`.agents`/`.visualqa` 等），恢复 `legacy_base64_baseline.json`/`legacy_assets.lock.json`、拒软链，与 `baselineTree` 比对区分无变更（`SnapshotCommitUnchanged`）、首次仅改 `SPEC/`（`SnapshotCommitSpecOnlyFirst`）与完整代码变更（含 `SkipJSBuild` 优化）；`BuildAndVerify`（`120s`）自动注入 `__craft_gamestate_v1__.js` 与 `__craft_gamestate_qq_v1__/`。

## 链路 3：模型路由、Retry v3、思考断流重试与上下文压缩 / 栅栏

- **包装序**（`runtime/modelruntime/runtime.go:3`）：`moderation → retry → accounting → instrumentation → output guard → provider`。
- **三层重试机制**：① TokenHub `429003`（body≤`64KiB`，`attempts=3`/`window=90s`/`firstDelay=15s`/`jitter=3s`/`spacing=1s`）；② 传统 `modelRetryModel`（上下文超长按 `0.7` 收缩；默认禁重试码 `[70302]`；**`retryReasoningBuffer`** 暂存正文前的纯思考分片上限 `1024` 帧 / `1 MiB`，思考中途断流仍可安全重试）；③ `WebRetryController`（v1 受 run 窗 `30s..600s` 与 `1..8` 次限；v2/v3 单调用独立计数无全局窗 `MaxRecoveryMs=0`，v3 允许 `0..1000` 次且 `0`=不限次；退避 `{5,15,45,90,90}s × [0.8,1.2]`；Hunyuan `4029` 重试 / `4030` 立即失败）。
- **降级阶梯与压缩**（`capacity.go:37-54`、`runtime/context/`）：`clamp_output(1) → emergency_fit(2) → drop_rules(3) → drop_media(4) → fold_stale_tools(5) → below_output_floor(6)`；预算 `asciiBytes/4 + wideChars*1 + mediaItems*1500`；`SummaryAt=0.80`/`SummaryLowAt=0.50`/`SummaryMinGainFraction=0.10`/`SkipRecentTurns=8`/`MaxSummaryWords=1500`/`MaxOutputTokens=100000`；`maxUsageFeedbackEntries=8192`。
- **Checkpoint CAS 与 `HistoryFence` 互斥**（`checkpoint/store.go:219-267`、`history_fence.go:119-144`）：Redis 走同槽 `{16位hex}` Lua CAS，TDSQL 靠唯一索引 `uk_forge_agent_checkpoint_generation` 冲突检并发；`HistoryFence`（`30m`）区分共享 `"run"` 与独占 `"command"`（`/compact`/`/clear` 互斥，冲突返 `ErrSessionForkParentBusy`）。

## 链路 4：MCP 隔离、源码独立沙箱安全审核（v4）与 ACE 内容审核

- **MCP 隔离与串行化**（`capabilities/mcppolicy`、`runtime/agent/mcpset/toolset.go:16-82`）：受众分 `shared`/`client`/`web`，经 `BindShared` + `WithRunSessions` 按 Run 建独立会话并在 run 结束关闭；远程调用由 `semaphore.NewWeighted(1)` 串行化，关客户端 GET SSE（`WithClientGetSSEEnabled(false)`），`buildBudget=60s`/`serverTimeout=30s`/`reconnect=3`/`>40` 告警。
- **项目级安全审核 v4**（`POST /forge_agent/internal/security-review/project`，`project_review.go:24-350`）：一次性隔离 AGS 沙箱只暴露 `list_files`/`read_files`/`search_files`，`RunProjectReview` 最多 6 轮续推；**`projectReader` 强求 100% 连续读取覆盖**（`search_files` 不计覆盖）才允许 `passed=true`；禁将 `prompt_injection_attempt` 当普通 finding，仅报 `high`/`critical`（≤8 条），`evidence` 须 `8–160 runes` 经 `op:"locate"` 唯一命中；全链路 **fail-closed**。
- **ACE 审核**（`platform/moderation/moderation.go:15-156`、`ace/reviewer.go`）：三态 `pass`/`replace`/`rewrite`；针对 **`SegmentToolArguments`** 禁局部替换，命中 shielded 立即强制 `VerdictRewrite` 并短路取消后续批次；`14000B`/批 `10`/并发 `4`/`3s`/`15s`/重试 `2`/fail-closed。

## 链路 5：Goal 控制面（v5）、双隔离验收沙箱与积分/VisualQA/双写遥测

- **Goal 状态机（13 态）与预算差异**（`goal/spec.go:82-121`、`goal/production.go:212-268`）：6 终态 + 7 非终态；`ResolveBudgetPausePolicy`：`TimeExceeded` 一律转 `PAUSED`；Web Goal（`web-goal:` 前缀）的 `PointExceeded`/`TurnExceeded` 直入 `PAUSED`（并支持历史 `BUDGET_EXHAUSTED→PAUSED` `+50000/+50` 恢复），非 Web Goal 直接进终态 `BUDGET_EXHAUSTED`；`VerificationBlocker` 与 `ProductionNeedsInput` 均须**连续 3 轮**才进 `BLOCKED_NEEDS_HUMAN`。
- **双沙箱机器验收**（`goal_verify.go:45-179`）：`goal-build-<ticket>`（`MatchGoalSnapshot` 核指纹 + `BuildAndVerify` 发 COS `preview/`）→ 干净 `goal-qa-<ticket>`（不挂源码快照，仅拉静态 dist，降权 `user` 跑内嵌 `goal_browser.mjs` `120s`）；通过须同时满足 `ValidatorID=="web-js-gameplay-probe"`、`DefinitionHash==sha256(gameplay-probe.json)`、`InteractionAssertions>0`、`Steps>0`。
- **VisualQA、积分与遥测**：`game_visual_qa` 截图**绝不写入**主会话历史（详见 [details/forge-runtime-sandbox-infra.md](details/forge-runtime-sandbox-infra.md) 5 类预算终止与 JS2D early-skip）；积分 `BeginCall→CommitCall→chargeBatch`（`FOR UPDATE SKIP LOCKED`）→ `:8083 PointService.Charge`；Langfuse/CLS 回环 OTLP 分发器热更与 `cls_transform.go` 修正详见附录。
