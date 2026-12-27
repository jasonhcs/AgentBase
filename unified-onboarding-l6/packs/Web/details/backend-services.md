# Craft Web · 后端服务、定时任务与公共组件明细（无损附录）

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 确定性账本：[../generated/backend-inventory.json](../generated/backend-inventory.json) · [../generated/schema-inventory.json](../generated/schema-inventory.json)

## 1. `backend/control.sh` 进程集合 `[Script]`

- `BUILD_NAMES`（共 **11** 个）：`mainserver`、`chathost`、`audit`、`ingame`、`aigc`、`idip`、`gamestate`、`webapi`、`gateway`、`migrate`、`ingamemigrate`
- `RUN_NAMES`（共 **8** 个，默认 `start` 无参先并行起前 7 个，最后起 `gateway`）：`mainserver`、`chathost`、`audit`、`aigc`、`idip`、`gamestate`、`webapi`、`gateway`
- `OPT_NAMES`（按需，不随默认 `start`）：`ingame`
- `TOOL_NAMES`（一次性工具）：`migrate`、`ingamemigrate`
- 走 `serverkit.Run`（**7** 个）：`mainserver`、`chathost`、`audit`、`ingame`、`idip`、`gamestate`、`gateway`
- 不走 `serverkit.Run`（**4** 个）：`aigc`、`webapi`、`migrate`、`ingamemigrate`
- `start` 启动前调用 `preempt_foreign()` 停掉本机其它 checkout 同名实例 `[Read]`；`migrate` 通过 grep stdout 完成标记（`AutoMigrate 完成` 等）判定成败 `[Script]`。

## 2. `app/idip` 额外配置与连接池 `[Script][Read]`

- 源码：`backend/app/idip/main.go:46-54`
- `Setup` 内额外调用 `webapicfg.InitFromRainbow()` 加载 「webapi/app.yaml」（失败直接 `log.Fatalf`），用于同进程执行 UGC 治理类指令（删评论、发系统消息、清私信、改用户资料等）。
- `webapimodel.SetDbPoolOverride(maxOpen, maxIdle)` 收敛 `instance_agent` 连接池：默认 **`50 / 25`**（「webapi/app.yaml」 的 `idip_db_max_*_conns` 可调）。

## 3. `app/audit` 后台任务周期与泳道规则 `[Script][Read]`

- 源码：`backend/app/audit/main.go`
- 仅非泳道（`!envchain.IsLane()`）运行：`point-grant`（2s）、`sms-batch`（`smsBatchDispatchPeriod = 1m`，无锁每副本独立跑）。
- 周期常量：
  - `announcementRefreshPeriod` = **`1m`**（`time.Minute`，singleton）
  - `notificationDispatchPeriod` = **`30s`**（`30 * time.Second`，singleton）
  - `mailDispatchPeriod` = **`30s`**（`30 * time.Second`，singleton）
  - `grantEventPeriod` = **`1m`**，每轮上限 `grantEventRoundLimit` = **`10m`**（singleton）
  - `smsBatchDispatchPeriod` = **`1m`**
  - `opsPermExpireNotifyCheck` = **`1m`**，每轮 `opsPermExpireNotifyRoundTime` = **`10m`**（1h singleton 锁）
  - `assistant-workflow`：`RunLeader` **15s** 轮询

## 4. `app/webapi` 8 个定时任务与节奏 `[Script][Read]`

- 源码：`backend/app/webapi/main.go:124-138`（仅非隔离 E2E 模式 `isolatedE2EConfigDir == ""` 启动）：
  1. `StartAutoShareCron`
  2. `StartConcurrencyMonitorCron`
  3. `StartSurveyWjIPRefreshCron`
  4. `StartIdipSweepCron`
  5. `StartWorkGuestPoolRefreshCron`
  6. `StartWorkGuestH5RecRefreshCron`：每 **30 分钟**刷新 H5 游客推荐游戏分片快照（独立锁、独立 key）
  7. `StartHonorCron`（月度批次，DB 唯一键 + singleton 锁双幂等）
  8. `StartActiveGameUploadCron`：每天 **23:59:59 冻结在架游戏 ID，00:30 上报前一天在架游戏日报**（tlog `CreatorActiveGameStatus`）

## 5. `app/ingame` 上游 `tbuspp` 服务与后台 worker `[Script]`

- `backend/app/ingame/trpc_go.yaml` 上游 **5** 个 `tbuspp/tsf4g` Client 服务：
  - `InGame.player.backend.PlayerForSvrService`
  - `InGame.account_map.backend.AccountMappingForSvrService`
  - `InGame.leaderboards.backend.LeaderboardForSvrService`
  - `InGame.lobby.backend.LobbyForSvrService`
  - `InGame.match.MatchService`
- `backend/app/ingame/main.go:37-39` 挂载的后台 worker：
  - `Leaderboard.RunCreateWorker`、`rm.RunMatchWorker`、`rm.RunRoomStateWorker`、`rm.RunAdminCleanupWorker`、`Social.RunWorker`、`Analytics.RunWorker`、`multiplayerready.Run`

## 6. 防沉迷（`backend/biz/service/health_profile.go` / `backend/biz/service/play_session.go` / `backend/config/config_auth_gateway.go`） `[Script][Read]`

- `healthRequestTimeout(p)`（`backend/biz/service/health_profile.go:53-59`）：`TimeoutMs <= 0` 时兜底 **`2 * time.Second`**（2 秒）。
- 三套互斥 Redis 闸门键（`scope` 为 `login` 或 `timing`）：
  - `health:gate:game:{scope}:{uid}`（G 游玩页）
  - `health:gate:minor:{scope}:{uid}`（M 未成年人模式）
  - `health:gate:native:{scope}:{uid}`（原生壳）
- 扫描任务 `StartPlaySessionSweepCron`（`backend/biz/service/play_session.go:48-50`）：`playSweepInterval = 30s`、`playSweepLockKey = "play_session_sweep:lock"`、`playSweepLockTTL = 25s`（无自动续租）。

## 7. `backend/component/ace/cache.go` 内容审核缓存 `[Script][Read]`

- `VerifyTextCached`：key 为 `text:{SceneID}:{sha256(Text)}`（不含用户）；
- **通过缓存 `1h`**、**不通过缓存 `10min`**（含 `FilteredText` 屏蔽文）；
- **调用失败（`Code < 0`：超时/网络/回包异常）不缓存**，下次重新送审；
- 未配置或开关未命中时绕开缓存读写，保证开关热更即时生效。

## 8. `backend/component/cos/url.go` 路径与生命周期规则 `[Script][Read]`

- 通用临时前缀 `BuildTmpPath` → `tmp/{env}/{sub}/...`，由 COS 桶生命周期规则 **7 天自动过期**（无后端清理逻辑），仅限 `audit-shot` 等“用完即弃”对象。
- **禁造 `{env}/temp/`**。
- **封面**（用 `BuildUserConvVersionPath`）、**参考图**（需与资源记录同生命周期回显）、附件、快照、AIGC 产物、`getwxacode` 码均**严禁放入 `tmp/`**。

## 9. `dropLegacyTables` 精确删表清单 `[Script]`

- 源码：`backend/biz/repository/database_legacy_migrations.go:646-669`
- **环境限制**：仅**非 SQLite** 环境执行（`sqlite` 直接 `return nil`）。
- 共清理 **14** 张表（1 张非 `evolver_` + **13** 张 `evolver_*`）：
  - `competition_submission_like`
  - `evolver_kit_scores`、`evolver_kit_comparisons`、`evolver_scores`、`evolver_comparisons`、`evolver_evolution_rounds`、`evolver_evolve_runs`、`evolver_generations`、`evolver_kit_runs`、`evolver_tasks`、`evolver_serve_requests`、`evolver_golden_tasks`、`evolver_golden_kits`、`evolver_policies`
