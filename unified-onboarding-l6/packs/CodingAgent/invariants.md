# CodingAgent · 系统不变量、门禁规则与切斯特顿栅栏（V3）

> `last_verified_commit`: `d02804e7c7ee8c5b46cfb033d7bd811efe952b7f`

| ID | 不变量 / 坑点 | 违背后果 | 源码锚点 | 验证方式 |
|---|---|---|---|---|
| **INV-01** | 严格 6+2 单向 DAG：`api → orchestration → runtime → capabilities → sandbox → platform → infra → domain`（无白名单） | 反向依赖破坏分层隔离 | `quality/architecture_import_test.go:60-118` | `go test ./quality/...` |
| **INV-02** | `api`–`platform` 6 业务层非测试 `.go` ≤ **1,000 行**（软 600）；全 monorepo 函数参数 ≤ **5 个**（HEAD 当前 1 处违例） | 门禁失败（`visualqa/tool.go` 已达 999 行！） | `quality/layout_test.go:18,33`, `parameter_limit_test.go:14` | `go test ./quality/...` |
| **INV-03** | 生产业务错误必用 `infra/errorcode`，禁 `fmt.Errorf` / `errors.New` / `trpc errs.{New,Newf}`，禁 `errorcode.Errorf` `%w` 与嵌套包装 | 丢失错误码投影与门禁失败 | `quality/error_code_doc_test.go:151-192` | `go test ./quality/...` |
| **INV-04** | `spec/errors.json` 与 `docs/ERROR_CODES.md` 必须 142/142 对齐（`7\d{4}`） | 跨仓/前端错误文案失步 | `spec/errors.json`, `quality/error_code_doc_test.go` | `verify_pack.py` |
| **INV-05** | `orchestration/chat` 禁引 `runtime/agent`、`domain/sse` 与 protobuf `forge_agent`；`Engine` 禁含 `AgentService` 字段（经 `api/chat_assembly.go` 注入 Port） | 编排层耦合装配/线缆实体，触发双门禁失败 | `quality/architecture_import_test.go:23-25,111-113`, `layout_test.go:44-68` | `go test ./quality/...` |
| **INV-06** | `platform_proxy.go` 是沙箱访问平台唯一白名单入口，禁传 9 精确头 + `x-artifact-*`、禁重定向；`conversation_id` 须全量校验 | 沙箱窃取凭据或 HPP 越权 | `orchestration/webv2/platform_proxy.go:21-404` | 单测 |
| **INV-07** | 5 个 HMAC 委托域密钥 `>=32B`、无填充 base64url、`iat∈[now-60,now+30]`、`exp-iat<=maxAgeSec` | 伪造 Web 请求或重放 | `api/internal/webauth/webauth.go:24-128` | 单测 |
| **INV-08** | 跨仓 N / N-1 两段式兼容；`internal/*pb` 仅从 `LightGameAI` 同步勿手改 | 双仓独立发布窗报错 | `AGENTS.md:29`, `servers/forge-agent/AGENTS.md:44` | `verify_cross_repo.py` |
| **INV-09** | `trpc_go.yaml` 禁写 `${VAR:-default}`（默认值统一在 `trpc_env.go` 于 `trpc.NewServer()` 前填入）且禁写死 `callee_metadata` | 占位符静默变空或破坏泳道路由 | `trpc_env.go:3-31,60-70`, `trpc_go.yaml:117-132` | `TestTRPCConfig` |
| **INV-10** | 正式发布 `Dockerfile` 不加 `-tags embedstatic`（走 `/data/code/static`）；仅 `make build-linux` 热更内嵌解压 `forgeagent-static-*` | 镜像膨胀重复副本或漏上下文 | `embed_static.go:1-40`, `deploy/docker/release/Dockerfile:47-63` | 双构建检查 |
| **INV-11** | `runtime/agent/context_pipeline.go:854` 传空 `ToolPayloadBudget{}` 打 `000000` 为**刻意占位符**（`finalizeToolBudget` 压尾覆写） | 误删致工具声明 token 预估偏差 | `context_pipeline.go:537,599-603,854` | 切斯特顿栅栏 |
| **INV-12** | `assembly.go:316` `limitStoryReviewModel` 通过 `baseOpts` 仅作用于 `story-review` 子 Agent（非 Bug） | 误改破坏 `1024 tok / low` 限额 | `story_review.go:89-90`, `assembly.go:352` | 切斯特顿栅栏 |
| **INV-13** | Goal 必用独立 MySQL 8.0（禁 TDSQL 分片，因 `FOR UPDATE SKIP LOCKED`）+ `READ COMMITTED`；TDSQL 分片表 `shardkey=user_id` 须在句末/ASCII/不可改/索引 `<3072B` | 跨表锁报错、索引超长或写路由错乱 | `deploy/sql/goal_mysql.sql:3-23`, `runner_session_tdsql.sql:20-36` | `schema_consistency_test.go` |
| **INV-14** | `platform/moderation`（`SegmentToolArguments` 强制 `VerdictRewrite`）与 `security_review`/`project_review v4`（100% 连续读覆盖）全链路 **fail-closed** | 审核故障放行违规或漏审代码 | `platform/moderation/moderation.go:15-156`, `project_review.go` | 单测 |
| **INV-15** | `runtime/modelruntime/runtime.go` 包装序固定：`moderation → retry → accounting → instrumentation → output guard → provider` | 重试漏独立记 `callID` 或跳过审核 | `runtime/modelruntime/runtime.go:3`, `usage_accounting.go:240-250` | 单测 |
| **INV-16** | `memory` `TDAI_PROMPT_MODE∈{chat,code}` 单副本；`temporal` `NUM_HISTORY_SHARDS=512` 不可逆；`aigc` 写 `.agents` 恒 fail-closed | 服务拒启、集群废掉或覆写只读提示词 | `servers/memory/deploy/entrypoint.sh:28-36`, `sandbox/adapter/adapter.go:356-365` | 部署/单测 |

## 置信度边界说明

- **已实测 `[Exec]/[Script]`**：`go test -mod=readonly -short -count=1 ./...` 全 80 包探测（63 PASS / 14 无测 / **3 FAIL**：`.`、`quality`、`runtime/agent`）、`extract_pack.py` 9 份 JSON 账本与 22 个源码指纹探针、`verify_cross_repo.py` 跨仓双向对账。
- **未执行运行态集成验证**：未连线上 MySQL/TDSQL/Redis/AGS/COS/Rainbow/Langfuse；并发锁序/死锁/panic 类风险为**静态代码路径证据 `[Read]/[Infer]`**。
