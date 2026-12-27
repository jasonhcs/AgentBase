# Craft Web · 系统不变量、隐式规则与切斯特顿栅栏

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`

| ID | 不变量 / 坑点 | 违背后果 | 源码锚点 | 验证方式 |
|---|---|---|---|---|
| **INV-01** | 后端 `component/` 禁新增引用 `biz/`（存量 5 处破窗见 `generated/dep-graph.json`）；`biz/service` 单向 `工作流 → 实体/能力 → repository` | 循环依赖、跨层污染 | `backend/component/AGENTS.md:3`, `backend/biz/AGENTS.md:29-37` | `generated/dep-graph.json` + code review |
| **INV-02** | `app/aigc` 与 `app/gamestate` 必须**单副本**部署 | AIGC 上游并发成倍击穿；gamestate 在线时长段分裂/重复结算 | `backend/app/aigc/internal/queue/scheduler_limits.go:19-35`, `backend/app/gamestate/internal/session/store.go:15` | 部署副本数核查 |
| **INV-03** | `app/migrate` 是唯一 AutoMigrate 入口；`chathost` 仅只读 `CheckContextSchema` | 多副本启动 DDL 锁竞争/ schema 漂移 | `backend/app/migrate/main.go:167`, `backend/app/chathost/main.go:62-64` | `rg AutoMigrate backend/app` |
| **INV-04** | `chathost` 的 `saveRunStart` + `RegisterActiveRun` 必先于 `Forge.StartRun` | 孤儿 run 无法被 reaper 回收或 SSE 丢失元信息 | `backend/app/chathost/internal/bff/chat_service.go:830-852` | `backend/app/chathost/internal/bff/bff_test.go` |
| **INV-05** | `FinalizeRun` / `ReadAllEvents` 在流触顶 200k 时须额外 `ReadLastEvents(16)` | 长运行丢失 `EventMessageEnd` 导致无限悬挂 | `backend/app/chathost/internal/core/stream_store.go:278-291` | 单测覆盖 |
| **INV-06** | `chathost` `backend/app/chathost/trpc_go.yaml` 中 `routename` filter 必排在 `galileo` 之前 | 指标/Span 全部退化成未聚合 URL 炸爆基数 | `backend/AGENTS.md:56`, `backend/app/chathost/trpc_go.yaml` | 启动/监控核验 |
| **INV-07** | `finalizeVersionCreation` 严格三阶段：DB 定态 → 首帧 WS → 异步构建 | 前端提前收到构建终态或旧预览路由倒挂 | `backend/biz/service/version_commit.go:288-365` | 版本提交单测 |
| **INV-08** | 版本号在 `conversations` 行锁内 `Unscoped MAX(version)+1`（含软删） | 版本号复用覆盖历史 COS 路径或分享链接 | `backend/biz/repository/version_repository.go:279-314` | 并发提交测试 |
| **INV-09** | `PointService` 为 `point_*` 唯一写入口；`occurred_at` 归属账务日，禁手写 `created_at` | 余额与批次明细漂移、日结对账失败 | `backend/biz/AGENTS.md:61-68`, `backend/biz/service/point_service.go` | `point_*_test.go` |
| **INV-10** | `LookupAIGCPrice` 严区分免费（`0, true`）与未配置（`0, false`） | 配漏价格被当 0 积分无限白嫖 | `backend/config/rainbow.go:416-426` | `config` 单测 |
| **INV-11** | `creator` 登录记录/登录赠送**不在网关登录触发**，只在本人调 `Balance`/`Consume`/`RetryConsume` 记 | 运营发放/挂账核销/退款误替用户签到 | `backend/biz/service/point_grant_ops.go:27-89`, `backend/biz/AGENTS.md:63` | 积分规则单测 |
| **INV-12** | 网关 `PolicyUnset` 拒全量，`routes`/`access_rules` 空表 `Fatalf`，未命中默认仅 `creator` | 匿名裸奔或权限提权 | `backend/app/gateway/main.go:294-299`, `backend/app/gateway/internal/auth/access.go:161-210` | `gateway` 单测 |
| **INV-13** | `previewproxy` 对发往上游 AGS 的**出站请求头**执行严格白名单（`buildAllowlistedUpstreamHeaders`, `backend/app/gateway/internal/previewproxy/proxy.go:471-486`），对返回浏览器的**响应头**采用黑名单删头（删 `Set-Cookie`/原 CSP/原 CORS）+ 强制不透明 `CSP: sandbox ...` 安全头覆写（`enforceSandboxResponseHeaders`, `backend/app/gateway/internal/previewproxy/proxy.go:496-518`） | 沙箱恶意游戏窃取主站 Cookie/凭证（XSS 逃逸） | `backend/app/gateway/internal/previewproxy/proxy.go:242-290` | 代理安全单测 |
| **INV-14** | `/internal/forge-toolbox/*` 常量时间验 `Lightgameai-Internal-Token` 后**立即删头** | 内部令牌向后透传泄露 | `backend/app/mainserver/internal/module/clientagent/internal.go:21-108` | 鉴权单测 |
| **INV-15** | 业务错误码必须整颗 `*errcode.Error` 向上抛；新码必归类 `backend/biz/errcode/metric.go` | `fmt.Errorf("%s: %w", Msg, err)` 丢失码退化为 `ErrUnknown`（**`10000`**，`backend/biz/httputil/request.go:82`、`backend/biz/errcode/errcode.go:104`；⚠️ `.cursor/rules/backend.mdc:27` 写 `50000` 为过时漂移，50000 不存在于 `backend/biz/errcode/errcode.go`）；未归类计入 `exception` 误告警 | `backend/biz/errcode/errcode.go:22-63`, `backend/biz/errcode/metric.go:156-168` | `errcode` 单测 |
| **INV-16** | `aigc_env` 开启泳道时 `env_name` 为空拒启动；接管后的 `processing` 行不续跑 | 泳道互相抢跑/污染生产 AIGC 队列 | `backend/biz/repository/aigc_env.go:13-31`, `backend/app/aigc/internal/queue/env_takeover.go:29-113` | 泳道单测 |
| **INV-17** | 防沉迷 G/M 用户级锁用唯一 token + Lua 释放；TTL ≥ `3*timeout_ms+2s`；`12` 失败不扣 `PendingSec` | 误删他人锁、并发进入双发 `11`、失败吞时长 | `backend/biz/service/play_user_session.go:38-55`、`backend/biz/service/play_user_session.go:104-132`、`backend/biz/service/play_user_session.go:507-515`, `backend/component/redis/lock.go:25-36` | `backend/biz/service/play_user_session_test.go` |
| **INV-18** | 宵禁（`adult_curfew` / `minorScene=nightLimit`）禁进 `renewUrl` 续期 | 违规允许未成年人模式深夜续期 | `frontend/src/stores/minorModeStore.ts:203-222` | `minorMode` 单测 |
| **INV-19** | 跨仓 N / N-1 兼容两段式变更 | 独立发布窗口内 CodingAgent ↔ Web 全线报错 | `AGENTS.md:46` | 联调验收 |
| **INV-20** | 前端生产代码零循环依赖（Tarjan SCC=0）+ 单向分层 + `ops/api` 零 store 依赖 | 构建/初始化顺序崩坏、管理端耦合主站状态 | `script/verify-parity-contracts.mjs:436-737` | `node script/verify-parity-contracts.mjs` |
| **INV-21** | 本地推版必先 `markLocalVersion` 再调接口更新 `latest_version_id` | 本标签页新版本被误判外部更新弹“覆盖草稿” | `frontend/src/stores/versionStore.ts:547-582` | `versionStore` 单测 |
| **INV-22** | `authStore.checkAuth()` 缓存正结果、**永不缓存负结果**；`authGeneration` 防过期回写 | WOA 静默登录恢复后仍永久卡游客态 | `frontend/src/stores/authStore.ts:294-331` | `authStore` 单测 |
| **INV-23** | 跨源工具桥必验 `!destroyed && event.source === source && event.origin === ctx.editorOrigin` + `epoch` | 跨源/换包后任意页面伪造填入草稿或乱序串包 | `frontend/public/tool-bridge/craft-fill-host.js:60-80`, `frontend/src/utils/craftHostBridge.ts:98-118` | 桥接单测 |
| **INV-24** | `toSameOriginRuntimeUrl` 仅 `DEV` + IP 字面量 + 非受保护编辑器路径下换 origin 不改 path | 生产误走反代；Chrome Local Network Access 封禁 dev 回调 `/api/*` | `frontend/src/utils/url.ts:195-201` | `frontend/src/utils/__tests__/url.test.ts` |
| **INV-25** | 切号必通过 `frontend/src/stores/accountLifecycle.ts` 的 `registerAccountReset` 清理用户态；`useAppWsAndStartupBoot` `flush: 'sync'` 销毁旧 WS | 串号泄漏上一账号消息、项目、WS 事件 | `frontend/src/stores/accountLifecycle.ts`, `frontend/src/composables/boot/useAppWsAndStartupBoot.ts:256-265` | 切号单测 |
| **INV-26** | `control.sh start` 内置 `preempt_foreign` 会停本机**其他 checkout** 的同名服务 | 误以为同机多目录可并行起同端口默认进程 | `backend/control.sh:433` | 查 `backend/control.sh` |
| **INV-27** | `gateway` M 闸门豁免移动 UA（iOS/Android/Harmony）；`mainserver` `backend/app/mainserver/internal/module/clientagent/aigc_proxy.go` **不豁免** | 手机壳无 `MinorModeGate` 会死锁；但代理通道仍兜底拦禁 | `backend/app/gateway/internal/auth/middleware.go:319-328`, `backend/app/mainserver/internal/module/clientagent/aigc_proxy.go:108-119` | 切勿“统一删掉”豁免 |
| **INV-28** | `frontend` 的 `xlsx` 在 dev/build **双外置**到 CDN；`frontend/vite.config.ts` build 强跑 `sync-wechat-shim.mjs --check` | 回引 CVE-2023-30533；微信模拟宿主与源码失步 | `frontend/vite.config.ts:54` | `pnpm build:dev` |
| **INV-29** | `game_fav` / `game_view` / `game_comments` 无 DB 唯一键，依赖 `webapi` 应用层去重 | 并发写入产生重复点赞/浏览记录 | `backend/app/webapi/model/migrate.go:34-98` | `webapi` 单测 |
| **INV-30** | `frontend/src/ops/components/RtxSelect` 必须隔离 Vue 2 `__ob__`（浅拷贝 `options`）且只改写 `element-ui`/`@tencent/cros-ui` 的 `vue` 导入 | 污染 Vue 3 响应式或导致全局 `vue` 解析崩溃 | `frontend/rtxSelectAliases.ts:19-116`, `frontend/src/ops/components/RtxSelect/RtxSelect.vue:44` | `pnpm build:dev` |

## 置信度标注（已实测 vs 静态推断）

- **已执行验证 `[Exec]/[Script]`**：`node script/verify-parity-contracts.mjs`（Check 1–11 全绿）、`go test -mod=readonly -short -count=1 ./biz/errcode/... ./component/agentserver/... ./app/chathost/... ./app/gateway/...`（16/16 测试包全绿）、`generated/dep-graph.json`（223 包静态图）、23 条源码指纹探针、历史工具 verify_cross_repo.py 跨仓对账。
- **未执行运行态集成验证**：未在本机起服、未连共享 MySQL/Redis/Rainbow、未先跑 `gen_proto` 编译 `app/mainserver` 或执行全部 1,725 文件集成测试。涉及并发竞态与 AB-BA 死锁的结论为**静态代码路径证据**，需构造集成测试复现后再修。
