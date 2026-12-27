# Craft Web · 数据模型、唯一写入方与存储契约

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 原则：只有 `app/migrate` 执行 schema 变更；任何业务进程严禁运行 AutoMigrate。

## 1. MySQL 迁移真相源（本表核对 4 处入口）

| 入口 | 源码位置 | 表数 | 失败策略 |
|---|---|---|---|
| 主库 `autoMigrateModels()` | `backend/biz/repository/database.go:24-236` | **172** 模型 | 硬失败 |
| 侵权兜底 `ensureInfringementBackendTables()` | `backend/biz/repository/database.go:362-393` | `detect_task` (仅 `!HasTable` 时 `AutoMigrate` 兜底建全表，`backend/biz/repository/database.go:370`) + `review_case`/`detect_task_asset`/`infringement_result_log` (仅不存在时 `CreateTable`) | 非 SQLite 兜底 |
| `webapiOwnedTables()` | `backend/app/webapi/model/migrate.go:34-98` | **27** 表 | **软失败**（逐表容错 + 回填 `BackfillCreatorStats`/`BackfillDefaultShareReason`） |
| `MigrateChatHostOwnedTables()` | `backend/app/chathost/model/model.go:16-29` | **1** 表（`chat_host_run_usages`） | 硬失败（`chathost` 启动只读跑 `CheckContextSchema`） |

### `app/migrate` 执行顺序与 `-only` 白名单（`backend/app/migrate/main.go:43-293`）
- 强制建表字符集：`DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci`。
- `-only` 支持 8 表白名单（`backend/app/migrate/main.go:232-255`）含 `game_play_events`、`ingame_leaderboards`, `project_resource_libraries`, `project_resource_library_commands`, `publish_review_jobs`, `external_game_audit_attempts`, `game_share_infos`, `inspiration_rounds`。
- 默认全量顺序（`backend/app/migrate/main.go:166-189` 依次调 `repository.AutoMigrate` → `webapi` → `chathost`）：其中主库 `backend/biz/repository/database.go:239-341` 执行 `renameLegacyColumns` → `migrateConversationEngineToTinyint` → `migrateSkillEnginesToNumeric` → `prepareAIGCQueueTimeColumns` → `prepareUserExpertNames` → 172 张 `AutoMigrate` → `reshapeLeaderboardIndexes`（`ADD _tmp → DROP → RENAME` 防唯一约束空窗）→ `ensureInfringementBackendTables` → `migrateAIGCQueueTimeColumns` → **10 个数据回填/清理函数**（位于 `backend/biz/repository/database.go:284-322`，非 `backend/app/migrate/main.go`）→ `dropLegacyColumns` → `dropLegacyIndexes` → `dropLegacyTables`（仅非 SQLite，删 `competition_submission_like` 与 **13** 张 `evolver_*` 表，精确名单见 [details/backend-services.md](details/backend-services.md) `[Script]`）；之后 `backend/app/migrate/main.go` 再调 `webapi` 27 表 → `chathost` 1 表。

## 2. 核心表归属与唯一约束（写幂等依据）

| 业务域 | 关键表名（归属） | PK / 关键唯一键 | 唯一写入方 / 约束 |
|---|---|---|---|
| **账号与权限** | `users` (biz)、`ops_admin_members` (biz)、`account_deregister_records` (biz) | `users`: PK `ID`, UK `idx_user_openid`, UK `StaffID`；`ops_admin_members`: UK `uk_oam_user_id`；`account_deregister_records`: UK `uk_deregister_dedup` | `user_service` / `ops_perm`；注销用户一律 401（含 `/me`） |
| **会话与版本** | `conversations`, `messages`, `versions`, `agent_artifact_commits` (biz)；`chat_host_run_usages` (chathost) | `conversations`/`messages`: PK `ID` (varchar64)；`versions`: PK `VersionID`；`agent_artifact_commits`: PK `RunID`；`chat_host_run_usages`: PK `AssistantMessageID` | 版本号在 `conversations` 行锁内 `Unscoped MAX(version)+1` 不复用；会话上下文/compaction 由 `forge-agent` 维护 |
| **资源库与引用** | `resources`, `resource_favorites`, `resource_revisions`, `version_resource_refs`, `conversation_resource_refs`, `project_resource_libraries`, `project_resource_library_commands` (biz) | `resource_favorites`: UK `(UserID, ResourceID)`；`resource_revisions`: UK `(ResourceID, RoundNo)`；`conversation_resource_refs`: PK `(ConversationID, ResourceID)`；`project_resource_library_commands`: UK `(ConversationID, RequestID)` | `resource_service` 状态机；ACE SceneID 按来源分流（AIGC 5103 / 上传 115） |
| **积分域 (15 表)** | `point_accounts`, `point_ledger_entries`, `point_lots`, `point_lot_allocations`, `point_login_reward_ranges`, `point_grant_batches`, `point_grant_batch_users`, `point_holds`, `point_charges`, `point_activities`, `point_rules`, `point_rule_tiers`, `point_scope_users`, `point_rule_switch_logs`, `point_rule_grants` (biz) | `point_accounts`: PK `UserID`；`point_ledger_entries`: UK `IdempotencyKey`；`point_lot_allocations`: PK `(LedgerID, LotID)`；`point_grant_batches`: UK `RequestKey`；`point_holds`: UK `AssistantMessageID`；`point_rule_grants`: UK `(RuleID, UserID, TierKey, PeriodKey)`；`point_charges`: PK `ID`（**无 UK tag**） | **`PointService` 唯一写入口，禁直写 `point_*`**；`occurred_at` 为账务归属时间，禁手工赋 `created_at` |
| **分享与游玩统计** | `game_share_infos`, `game_collection`, `game_play_sessions`, `game_player_first_seen`, `game_daily_stats` (biz) | `game_share_infos`: UK `ConversationID`；`game_collection`: UK `(UserID, ConversationID)`；`game_play_sessions`: UK `(AppID, SessionID)` | `game_share_info_service` / `version_share_service` |
| **微信/手Q** | `wx_adaptation*`, `user_wechat_bindings`, `creator_wechat_bindings`, `wechat_identity_locks`, `wechat_game*`, `wx_interest_tag*`, `qq_publish_{gates,reviews}`, `qq_hall_{games,config,themes,theme_games}` (biz) | `creator_wechat_bindings`: UK `UserID` / `OpenIDKey` / `UnionIDKey`；`qq_hall_games`: UK `(Scope, ConversationID, IsCurrent)` | QQ 绑定与微信独立登录共用 `wechat_identity_locks`，不互查归属 |
| **创作者/协议/推广** | `creator_activation_flows`, `creator_promoter_profiles`, `creator_invite_*`, `creator_agreements`, `kol_share_links`, `kol_share_link_plays`, `sms_{template,batch,batch_phone}` (biz) | `creator_agreements`: UK `Name`；`kol_share_links`: UK `code` & `(CreatedBy, RequestID, PlatformName)`；`sms_batch_phone`: UK `(BatchID, Phone)` | `send-sms` 只落批次头/明细，由 `audit` 定时分片下发 |
| **InGame/联机** | `leaderboards`, `leaderboard_scores`, `ingame_leaderboards`, `cloud_saves`, `version_multiplayer`, `multiplayer_{fleets,room_currents,room_visits,recent_players,room_policies,room_retirements,service_controls,player_bans,admin_logs}`, `game_invitations` (biz) | `leaderboard_scores`: UK `(AppID, BoardKey, Period, SeasonNumber, PlayerID)`；`cloud_saves`: UK `(AppID, PlayerID, SlotKey)`；`multiplayer_room_currents`: PK `(Scope, UID)` + UK `(Scope, EntryID)` | 仅后端 `app/ingame` 与 `mainserver` 协调 |
| **审核/冷却/小助手** | `aigc_output_violations`, `aigc_generation_cooldowns`, `appeal_records`, `minor_mode_{prompt,event}`, `external_game_text_audit_*`, `assistant_{conversations,messages,profiles}` (biz) | `aigc_output_violations`: UK `ResultKey`；`aigc_generation_cooldowns`: PK `UserID`；`appeal_records`: UK `uk_target_pending`；`assistant_*`: 复合 PK `(ID, UserID)` | 违规按 `ResultKey` 去重；冷却行锁串行累计 |
| **webapi 独有 27 表** | `announcement_{read,slap_record}`, `api_concurrency_{peak_minute,threshold}`, `dm_{messages,message_deletes,session_state}`, `game_{comments,fav,share_records,view}`, `comment_likes`, `search_record`, `star_keyword*`, `survey_{answer,webhook_log}`, `user_{blocks,follow,messages,privacy_settings,stats}`, `creator_{honors,guest_messages,guest_message_likes}`, `honor_computation_runs`, `nickname_blacklist` | `game_fav` / `game_view` / `game_comments` **无 DB 唯一约束**（应用层去重） | 由 `webapi` 维护；`migrate/AGENTS.md` 列出的 5 张旧申诉/举报表已过时且漏列 6 张新表（见 `hotspots-and-risks.md`） |

> `biz/models/` 中未进 `autoMigrateModels()` 的 7 个带 `TableName()` 模型：`assistant_memories`（旧表）、`game_comments`（webapi 迁表）、`detect_task`/`detect_task_asset`/`review_case`/`infringement_result_log`（`ensureInfringementBackendTables` 兜底）、`notification_template`。

## 3. Redis Key 空间与 TTL 契约

| 前缀 | 写入方 / 用途 | TTL / 并发语义 |
|---|---|---|
| `run:events:{runID}` / `run:cancel:{runID}` / `run:finalized:{runID}`（+ `:done:` PubSub）及 `run:meta:{runID}` | 前三者归属 `chathost` `StreamStore`（`backend/app/chathost/internal/core/stream_store.go`）+ `forge-agent` 写事件流；`run:meta:{runID}` 归属 `backend/app/chathost/internal/bff/stream_consumer.go:36`（非 `backend/app/chathost/internal/core/stream_store.go`）；`run:finalized:done:{runID}` PubSub 同时唤醒 `chathost` 自身 `WaitRunFinalized` 等待者与跨仓 `forge-agent` 对侧文件 CodingAgent/servers/forge-agent/orchestration/webv2/run_finalized.go | 24h；`MaxLen` ≈200k |
| `run:steer:receipts:{runID}` | `StreamStore` Lua 单调合并（`unknown(1)<accepted(2)<consumed/not_consumed(3)`） | 随 run 过期 |
| `run:active:index` / `run:active:{%s}` / `run:finalize:lock:{runID}` / `run:sys_cancel:{runID}` | 活跃 run 集合 / Forge 活性租约（**字面量 `{runID}` Hash Tag**）/ 收尾锁 / 系统取消去重 | 收尾锁 **30s**（`ReadAllEvents` 后单次调 `RenewFinalizeClaim` 续锁，后续同步 `GoalAction` 期间无后台周期自动续租）；系统取消 15s NX |
| `chathost:webgoal:ready:{env}` / `chathost:shared-dispatch:{convID}` | Goal 就绪 ZSet + Hash / 派发互斥 | 7d / 短期 |
| `chat:active:{convID}` / `chat:user:active:{uid}` / `chat:chathost:execution:{env}` | `chattask.Manager` 会话锁 / 用户在途 ZSet / 执行槽 | 5min，每 2min 续租 |
| `chat:mq:{model_id}:active\|:wait\|:wait_exp` | `chattask` 平台模型 PCU 排队（Lua 原子占槽） | 槽位 5min；等待心跳 30s |
| `preview:route:{convID}` | `chathost` / `gateway` `previewproxy` 预览路由 | 活跃 dev_server 30m（60s 节流续期） |
| `ws:room:{convID}:meta\|:log` / `ws:user:session:{uid}[:{plat_id}]` | `RoomJournal`（{convID} 同槽，留 200 条/内联补发 50 条）/ WS Hub 在线态 | 1h / 5min |
| `health:gate:{game\|minor\|native}:{login\|timing}:{uid}` | 防沉迷 G/M/原生壳闸门 | 由中控判决置/清 |
| `play:user_session:{uid}` / `play:users:active` / `play:user_lock:{uid}` | G 用户级防沉迷会话与分布式锁（归属 `backend/biz/service/play_user_session.go`，非 legacy `backend/biz/service/play_session.go`；Lua token 释放） | 会话 2h；锁 `max(15s, 3*timeout_ms+2s)` |
| `minor:user_session:{uid}` / `minor:users:active` / `minor:user_lock:{uid}` | M 用户级防沉迷会话与锁（归属 `backend/biz/service/minor_user_session.go`，非 `backend/biz/service/play_session.go`） | 锁同 G（按 `HealthProfileMinor`） |
| `play_session_sweep:lock` | `backend/biz/service/play_session.go` `StartPlaySessionSweepCron` (30s 周期；注：legacy `play:session:*` 会话键未单独展开) | 25s（无续租） |
| `lock:aigc:admit:[{env}:]{queue}` | `aigcsubmit` 跨副本队列 pending 准入锁（**异常 fail-open**） | 10s，等待 3s |
| `idip:func_ban:{uid}:{type}` | `gateway` `FuncBan`（**异常 fail-open**） | 由 IDIP 管理 |
| `auth:oauth:{hash}:request\|:code:{code_hash}` | 公共客户端 OAuth 授权（同槽 Lua 一次兑换） | 10min / 2min |
| `ingame:lock:*` / `ds:admission:*` / `social:pair:*` / `discover:*` | 联机互斥 / DS 授权 25h / 邀请锁 / 发现页缓存 60s±10s | 见 `backend/component/AGENTS.md:55-92` |

> **Redis Cluster Hash Tag 精确口径**：仅 `ws:room:{convID}:meta|:log`、`auth:oauth:{hash}:request|:code:*`、`chat:mq:{model_id}:active|:wait|:wait_exp` 与 `run:active:{%s}`（`backend/app/chathost/internal/core/stream_store.go:386`）在真实键名中使用字面量 `{...}` Hash Tag 强制同槽；上表其余键中的 `{runID}` / `{uid}` 仅为文档变量占位符，实际键名不含花括号。

## 4. COS 路径与价格真值规则

- **COS 路径**（`backend/component/cos/url.go`）：正式资产走 `BuildPath` → `{env}/{prefix}/...`；临时目录仅 `BuildTmpPath` → `tmp/{env}/{sub}/...`（7 天生命周期，仅限 audit-shot 等）；**禁造 `{env}/temp/`**；附件/快照/AIGC 产物/**封面/参考图**禁入 `tmp`（封面用 `BuildUserConvVersionPath`）`[Read]`。
- **AIGC 价格唯一真值**：七彩石 `gamemeta/AigcPricing.csv` → `config.LookupAIGCPrice(spec AIGCPriceSpec)`（单结构体参数，含 `Key/Tier/Model/Quantity`，`backend/config/rainbow.go:416-426`）；区分 `Points=0`（免费：`0, true`）与未配置（`0, false`），禁将缺失当免费。
- **配置分层**：通用业务走 「common/app.yaml」 + 「common/aigc.yaml」（可叠加 `RAINBOW_PERSONAL`）；`webapi` 与 `idip` 另读 「webapi/app.yaml」（**注意**：`backend/app/webapi/trpc_go.yaml:91` 实际读 `${RAINBOW_GROUP}` 而非 `backend/control.sh` 宣称的 `${WEBAPI_RAINBOW_GROUP}`）。
