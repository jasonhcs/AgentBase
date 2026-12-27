# CodingAgent · `forge-agent` Runtime、Sandbox、Platform、Infra 与 Domain 明细（V3 无损附录）

> `last_verified_commit`: `d02804e7c7ee8c5b46cfb033d7bd811efe952b7f`  
> 确定性账本：[../generated/forge-inventory.json](../generated/forge-inventory.json)

## 1. `runtime/agent/` & `runtime/context/` & `runtime/modelruntime/` `[Script][Read]`

- **`runtime/agent/`**：
  - `RunProjectReview`：`foldLimit = min(budget.MaxInputTokens, 160000)`，最多 `6` 轮续推（⚠️ 6 参违 `TestFunctionParameterLimit`）。
  - `mcpset`（`runtime/agent/mcpset/toolset.go:16-82`）：来源受众 `shared`/`client`/`web`（`domain/runinput/mcp_source.go:4-30`）；经 `BindShared` + `WithRunSessions` 按 Run 建独立会话并在 run ctx 结束关闭；`semaphore.NewWeighted(1)` 串行化远程调用、关客户端 GET SSE（`WithClientGetSSEEnabled(false)`）；`buildBudget=60s`, `serverTimeout=30s`, `reconnectAttempts=3`, `toolCountWarnThreshold=40`（单 server 失败 fail-open 跳过）。
  - `delivery`：`deliveryBuildCommand="npm run build"`, `deliveryBuildRetryCap=2`, `deliveryBuildTTL=2h`；`story_review`：`30s`, `MaxTokens<=1024`, `ReasoningEffort="low"`（fail-open）。
  - `goal_experts`：`expertSelectionStateKey="forge:expert-selection:v1"`；BYOK SSRF（`runner_personal.go:259,356-390`）`DialContext` 拒 non-public 与 CGNAT `100.64.0.0/10`、禁 redirect。
- **`runtime/context/`**：
  - `budget.Scale`（`budget/budget.go:19-23,68-73`）：默认 **`asciiBytes/4 + wideChars*1 + mediaItems*1500`**（保守模式 `Bytes() + mediaItems*1500`）。
  - `ContextCfg` 默认（`infra/config/context.go:38-63,108-118`）：`SummaryAt=0.80`、`SummaryLowAt=0.50`、`SummaryMinGainFraction=0.10`、`SkipRecent.MaxFraction=0.25`、`SkipRecentTurns=8`、`MaxSummaryWords=1500`、`MaxOutputTokens=100000`、`MediaTokensPerItem=1500`（⚠️ `setDefaults()` vs `Resolved()` 存在漂移）。
  - 存储持久化硬校验（`infra/config/storage.go:61,103` `RunnerSessionCfg.Validate`/`validateSessionBackend`、`infra/config/context.go:48-63` `validateSummaryDurability`、`runtime/agent/service.go:657` `supportsFencedCommands`）：开 `Summary.Enable` 须配持久化 Checkpoint（`redis`/`tdsql`）+ 持久化 Session（`validateSummaryDurability`）；开 `ContextCommands`（`/compact`/`/clear`）须不过期 `tdsql`（或本地 `inmemory`）会话配合 **`tdsql` Checkpoint**（`supportsFencedCommands`）。
  - `checkpoint`（`checkpoint/store.go:156-267,376-401`）：ID `ctx-<sha256[:6]>-<20位gen>`；并发 CAS：Redis 用同槽 `checkpoint:{<16位hex>}:<prefix>:history`/`:active` + Lua，TDSQL 直接 `INSERT` 靠 `uk_forge_agent_checkpoint_generation(user_id, checkpoint_id)` 冲突检测；`cleanupInterval=1h`/`cleanupUserBatch=500`/`probeTimeout=3s`。
  - `manager`/`compactor`/`projection`：`maxUsageFeedbackEntries=8192`（文档误写 1024）、异步摘要信号量 `16`、`maxSummaryFoldRounds=16`、工具截断 `4096/head=2048/tail=1024`、分块阈值 `EffectiveInputTokenBudget*3/5`；`CollapsedPayloadMarker="_forge_omitted"`、`defaultBoundaryWhitelist` 7 工具；`request_budget` 64 锁退化为 `UserID[0]%64`。
- **`runtime/modelruntime/`**：
  - TokenHub `429003` TPM（`rate_limit.go:37,92-112,176,306-314`）：body≤`64KiB`（仅 `io.EOF` 解析），`attempts=3`/`window=90s`/`firstDelay=15s`（翻倍或遵循上限 `24h` 的 `Retry-After`）/`jitter=3s`/`spacing=1s`（同 run 按 `model_alias` 错峰），收首个有效输出即停计时。
  - 传统 `modelRetryModel`（`retry.go:21-27,708-798`）：上下文超长单次收缩 `contextLengthRetryShrinkFactor=0.7`；默认拒重试码 `model_retry.deny=[70302]`；**`retryReasoningBuffer`** 暂存正文前纯思考分片（上限 **`1024` 帧 / `1 MiB`**），思考中途断流仍可完整重试不污染用户正文。
  - `WebRetryController`（`web_retry.go:46-71,510,724-789`）：v1 受 run 窗 `[30s,600s]`（平台默认 `RunMaxRetries=12`/`RunRecoveryWindowMs=300000`）与 `1..8` 次限；v2/v3 单调用独立计数无全局窗（`MaxRecoveryMs==0`），v3 允许 `0..1000` 次（`0`=不限次）；默认退避 `{5,15,45,90,90}s×[0.8,1.2]`；Hunyuan `4029` 按限流重试、`4030` 判 `model_unavailable` 立即失败；支持 `reasoning_repair`（`DropReasoning`）和跳 `gif`；`debug_fault` 仅 `v3 && MaxRetries==5`（TTL `2m`）。
  - **TokenHub Prompt Cache & Venus 对账（`provider.go:135-259,416-501`）**：仅当 `BaseURL` 精确匹配 **`https://tokenhub.tencentmaas.com/v1`** 时自动注入 `X-Session-ID` 与 `ExtraFields["prompt_cache_key"] = "<env>/<appName>/<userID>/<sessionID>"`；**`VenusResponseMiddleware`** 流式扫描 `"venusMarker"..."spanId"`（`maxScanPending=1MiB`）回填 Langfuse 与 `callReconRef` 供 `BatchGetCallPointUsage` 查询。
  - `capacity`/`accounting`/`gif`：`outputFloor=2048`/`summaryReserve=8192`/`mainReserve=4096`；commit 重试 `3` 次/`20ms`、`markUnreported=5s`、`commitCall=20s`；`gif_recovery` `Peek(8192)` / wire `64MiB`。
- **`runtime/{subagent,runevent,session,sessionfork}/`**：
  - `subagentlimit`（`infra/config/runtime.go:220-228`）：`MaxConcurrentPerRun=20`、`MaxConcurrentPerInstance=5000`、`SyncReservedSlots=1`。
  - `HistoryFence`（`runtime/session/history_fence.go:20,119-144`）：lease `30m`，前缀 `craft:command:`，`maxFenceReleaseTrials=15`；**共享 `"run"` 与独占 `"command"` 互斥**：多 `"run"` 可并发，但 `/compact`/`/clear`/媒体清理申请 `"command"` 遇任何活跃持有者（或 `"run"` 遇 `"command"`）即拒入并返回 **`ErrSessionForkParentBusy`**。
  - `runevent`/`session`/`sessionfork`：14 种 `FrameKind`、7 项 `bodyTagSpecs`、`asset_display≤1000`；TDSQL 池 `32/8/30m`（`TimeKeepDSN`）、整会话事件累计 `scrubTriggerBytes=16MiB`（单事件扫描 `>64KiB`/`LIMIT 512`）/`maxEventBytes=64MiB`；`sessionfork` 独立池 `4/1/30m`、`eventPageSize=200`/`4MiB`。

## 2. `capabilities/` 核心工具与插件参数 `[Read]`

- **基础工具**：`read_files`（`2000行/64KiB`）、`read_images`（≤`4`）、`write_file`（`48KiB`）、`edit_file`/`delete_file`/`list_files`/`search_files`/`run_program`/`run_shell`（默认 `300s`）、`read_outputs`（`64KiB`/上限 `256KiB`）；`maxBatchReadItems=16`/并发 `4`；`maxReplaceAllMatches=1000`。
- **`aigc` 配额与交付模式**（`capabilities/tools/aigc.go:222-237`）：`js`（`image:10,audio:7,sprite:3`，全 `DeliveryAwait`）；`js3d`（增 `skeletalmesh/staticmesh:5,sequence:3,particle3d:1`，**按 `category` 区分交付模式**：`texture-*/cover/audio/character2d/effect2d` 仍为 `DeliveryAwait`，仅 `skeletalmesh`/`sequence`/`staticmesh`/`particle3d` 为 `DeliveryFireForget`）；`aigcRunnerGraceMS=15000`、锁 `2h`、`maxAIGCJobEntries=4096`。
- **`game_visual_qa`（`visualqa/tool.go:32-38,204-299`、`budget.go:25-36,108-126,364-415`）**：
  - **截图绝不进入主会话历史**（仅交独立视觉模型分析）；`maxSteps=3`/`jsMaxSteps=3`、`browserDeadlineFloor=240000ms`、`brief≤1600 runes`、`rawVerdictMaxRunes=12000`、单图 `2MiB→1280×1280/256KiB base64/4MP`；`requires_webgpu` 技能 3 个（`realistic-underwater`/`trench-ecology`/`circuit-racing`）；`tool.go` **999 行**。
  - **5 类预算停止条件**：`duration`（默认 `30m`）、`total`（默认 `4` 次）、`visual_fail`（同一视觉失败 `3` 次）、`symptom`（同一症状默认 `2` 次）、`streak`（连续未验证默认 `2` 次）。
  - **JS2D early-skip（不消耗配额）**：AIGC 资产处于 `inflight`/`unwired`、`brief` 提及调试叠层、`expected` 涉及十六进制色值/像素/居中判断、或源码与步骤较上次无变化；Goal 模式下 `WithGoalReview` 标 `EvidenceScope`（`observation_only`/`browser_input_requested`/`debug_assisted`）。
- **`goal` 7 工具** / `skill/runtime`（`fabSkillName="js3d-fab"`, `catalogTTL=5m`, `cache=256`, `overview=32KiB`, `source=1MiB`, `maxDocs=32`, 深度 `8`） / `memory`（`1MiB`, 禁重定向, fail-open） / `websearch/wsa.go`（`/SearchPro`, `2MiB`, `hardMaxResults=20`, ⚠️ 未禁重定向）。

## 3. `sandbox/cloudsandbox/`、`platform/`、`infra/` 与 `domain/` 关键常数 `[Script][Read]`

- **AGS 执行与暂停**：`DefaultWebMaxConcurrentRuns=200`、`DefaultWebPreviewIdleMinutes=5`、`DefaultAGSTimeoutSeconds=1800`（最小 `300s`）、`DefaultAGSRegion=ap-guangzhou`、`DefaultAGSEndpoint=ags.internal.tencentcloudapi.com`、`SSECfg.AgentTimeoutSec=36000`；`agsReuseTimeout=30s`/`agsRenewTimeout=30s`/`waitEnvdReady=20s`（`250ms` 轮询）/`agsDefaultMaxLocalSessions=256`；不支持 `/pause` 时 `AGSExecutor.Pause`（`ags_executor.go:688`）将超时缩至 **`min(agsTimeout, 120)s`**；提交快照排除 `syncIgnoredDirNames`（`node_modules`/`dist`/`.git`/`.agents`/`.visualqa` 等）并区分 `SnapshotCommitUnchanged` / `SnapshotCommitSpecOnlyFirst` / 代码变更（`SkipJSBuild`）。
- **Relay / COS / Points / ACE**：Relay `32` 并发/`256KiB` 块/`2MiB` 行/`15s` 启动；COS `30s` 超时、`snapshotBlobConcurrency=16`、SigV5 `[now-60, now+300]`；`platformpoints` `3s` 超时/`attempt*200ms` 退避，`91001` → `ErrPlatformPointsShortage`；ACE `3s`/`15s`/并发 `4`/重试 `2`/`14000B`/批 `10`/`SceneID=5101`，`SegmentToolArguments` 强制 `VerdictRewrite` 短路取消后续批次。
- **`infra/` & `domain/`**：`SupportedEngines=["clarifier","js","js3d","ue","unreal"]`；`FORGEAGENT_LOCAL_OVERRIDE` 仅当 `FORGEAGENT_ALLOW_LOCAL_OVERRIDE=1`（`infra/config/loader.go:22,361`）且全 `dev|development` 时生效；`openairesponses` `store=false` + `skippedExtraFieldKeys` 7 项；`infra/telemetry/langfuse` `DefaultSecretRedactor` 脱敏 6 类凭证（PEM 私钥块、`sk-*`、`AKID*`、`gh[pousr]_*`、`Bearer *`、URL userinfo 密码）；`imageinput` `MaxPixels=80_000_000`/`2000×2000`/`5MiB`/`8张/轮`、32 级 `0.75` 缩放、JPEG 质量 `[80,85,70,55,40]`；`envchain` `POLARIS_ENV`/`POLARIS_BASE_ENV`/`X-Craft-Env-Chain`/`maxChainLen=4`。
