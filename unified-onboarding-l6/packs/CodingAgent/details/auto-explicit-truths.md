# 显性规则、守卫单测、服务配置与 CI 覆盖自动摘要（原版摘要，锚点复核）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782` · `[Script]` 零硬编码自动抽取（**无截断时与 `generated/explicit-truths.json` 等价，单任务检索可查 `generated/explicit-truths.json` 与原始文件**）
> **防误推铁律**：(1) 仓内规范文档（`.cursor/rules/*.mdc`）为人工/Agent 原则参考，**不等价于**静态门禁脚本自动检查项，**严禁将 `[人工规范]` 中的禁止项拼接入静态门禁脚本 Check 列表的括号举例中**，且内嵌伪代码凡标 `⚠️源仓.mdc漂移` 一律禁照搬；(2) 单服务 YAML 配置与 `[GuardTest]` 仅作用于其所在单服务/目标包，**严禁泛化**；(3) **严禁仅凭裸 `Test*` 函数名字面词反推或编造 Go struct 字段、配置键或业务实现目录**——未明文记载时一律标注「知识包未记录」。

## 1. 仓内显性硬规范（`.cursor/rules` 等 · 仅人工规范，非静态门禁脚本 Check）
> **严格边界（人工规范 ≠ 静态门禁脚本 Check）**：本节全部条目仅来自人工规范文档，**严禁把本节任一禁止项（如旧 composable/API 禁令）归入静态门禁脚本 Check N 的自动拦截清单**；静态门禁脚本真实硬编码清单见下方第 5 节。
- **`.cursor/rules/documentation-size.mdc`** `[人工规范·非自动门禁脚本Check]` — 渐进阅读、单一事实来源与文档规模
  - `[人工规范]` L8: - `AGENTS.md` 只放目录导航、必须知道的局部边界和验证入口；先按任务定位，再读匹配规则和源码。不列全仓文件，不要求通读所有链接。
  - `[人工规范]` L12: - 修改文档同步检查路径、命令、术语及反向链接；删除前确认是否还承载唯一的安全约束或验证证据。
- **`.cursor/rules/error-contract.mdc`** `[人工规范·非自动门禁脚本Check]` — 自产错误唯一来源、边界转码与直接透传
  - `[人工规范]` L2: description: 自产错误唯一来源、边界转码与直接透传
  - `[人工规范]` L8: - 稳定错误码与默认 human 文案唯一真源在仓库根 `spec/errors.json`（每项一行）；新增或修改错误码时同步更新 `servers/forge-agent/infra/errorcode/codes_gen.go` 与 `servers/forge-agent/docs/ERROR_CODES.md`，并运行 `cd servers/forge-agent && go test -count=1 ./quality/...`（`TestErrorCodeDocMatchesRegistry`）校验三者一致，禁止新增独立数字 / 字符串身份。 [实测 `TestErrorCodeDocMatchesRegistry` 检查目标=[ERROR_CODES.md, spec/errors.json]，勿盲信规范文案范围]
  - `[人工规范]` L9: - 统一使用 `infra/errorcode`（`trpc.app.ForgeAgent/infra/errorcode`）；对象只有 Code / Message 和不序列化的原始原因，不生成反查表、Lookup / MustLookup / New(code) / ClassifyCode、白名单或二次转换组件。
- **`.cursor/rules/go-parameter-limit.mdc`** `[人工规范·非自动门禁脚本Check]` — Keep Go function and method parameter lists to five or fewer
  - `[人工规范]` L9: - 新增第 6 个参数时，必须先重构为具名参数 struct、options struct，或提取职责对象。
- **`.cursor/rules/typescript-file-size.mdc`** `[人工规范·非自动门禁脚本Check]` — TypeScript source files must stay under 500 lines with coherent module splits
  - `[人工规范]` L2: description: TypeScript source files must stay under 500 lines with coherent module splits
  - `[人工规范]` L8: - 单个 `.ts` / `.tsx` 文件不得超过 500 行（含空行、注释和测试文件）。
  - `[人工规范]` L9: - 接近或超过上限时，按单一职责拆成具名模块或目录，禁止靠压缩格式、合并语句规避限制。
  - `[人工规范]` L10: - 拆分必须保持职责清晰、命名可读、避免循环依赖；禁止仅为凑行数做机械切割。
  - `[人工规范]` L11: - 禁止往已经接近或超过上限的文件继续堆逻辑；新能力放到新模块，原文件只留薄调用。
  - `[人工规范]` L12: - 修改已超限文件时，不得继续无序扩张；应在当前改动范围内完成合理拆分。

## 2. 服务 YAML 精确名、端口、协议、超时、Filter 与 Profile 开关
> **单服务作用域**：每行仅对该单个服务 YAML 生效；`profiles=default(未限profile_types)` 表示未限制 `profile_types`，严禁把某单服务的 `profile_types=['cpu']` 泛化到其他常驻服务。
- `servers/doc-sync/trpc_go.yaml` · `profiles=off`：`trpc.lightgame.doc_sync.httpapi` (`:8080`, `http_no_protocol`, timeout=`0`)
- `servers/forge-agent/trpc_go.yaml` · `profiles=default(未限profile_types), disable_trace_body=true, slow_ms=1000`：`trpc.lightgame.forge_agent.trpc` (`:${TRPC_PORT}`, `trpc`, timeout=`500000`)；`trpc.lightgame.forge_agent.httpsse` (`:${HTTPSSE_PORT}`, `http_no_protocol`, timeout=`0`, filters=[envchain])；`trpc.lightgame.forge_agent.http` (`:${HTTP_PORT}`, `http`, timeout=`500000`) ｜ clients(4, global=[galileo→simpledebuglog]): `trpc.lightgame.forge_agent.trpc` (trpc, timeout=500000)、`trpc.lightgameai.mainserver.PointService` (svc=trpc.lightgameai.mainserver.InternalService, trpc, timeout=3000, filters=[web_internal_auth])、`trpc.lightgameai.mainserver.ModerationService` (svc=trpc.lightgameai.mainserver.InternalService, trpc, timeout=3000, filters=[web_internal_auth])、`trpc.lightgameai.mainserver.InspirationService` (svc=trpc.lightgameai.mainserver.InternalService, trpc, timeout=3000, filters=[web_internal_auth])
- `servers/wecom-bot/trpc_go.yaml` · `profiles=off`：`trpc.app.WecomAssistBot.health` (`:8080`, `http_no_protocol`, timeout=`2000`)

## 3. 配置真源默认值与本地直连映射表（`config/*.go`）
- **`servers/forge-agent/sandbox/cloudsandbox/limits.go`**：
  - 默认值/常量：`MaxSourceFiles:defaultMaxSourceFiles`、`MaxRegularFileBytes:defaultMaxRegularFileBytes`、`MaxWorkspaceTotalBytes:defaultMaxWorkspaceTotalBytes`、`MaxAssetUploadBytes:defaultMaxAssetUploadBytes`、`MaxRemoteReadBytes:defaultMaxRemoteReadBytes`、`MaxBuildSyncFiles:defaultMaxBuildSyncFiles`、`MaxBuildSyncTotalBytes:defaultMaxBuildSyncTotalBytes`、`MaxSkillZipFiles:defaultMaxSkillZipFiles`、`MaxSkillZipTotalBytes:defaultMaxSkillZipTotalBytes`、`ProxyDefaultBodyBytes:defaultProxyDefaultBodyBytes`、`ProxyMultipartBodyBytes:defaultProxyMultipartBodyBytes`、`ProxyMaxResponseBytes:defaultProxyMaxResponseBytes`

## 4. 配置 / 架构 / 契约守卫单测清单（仅守卫所在包/目标配置，非全仓通用、非业务实现目录）
> **精确作用域与防脑补铁律**：每条 `[GuardTest]` 仅提供真实存在的单测文件路径与 `Test*` 名称，用于精准定位和运行 `go test`；严禁将单服务守卫泛化为全仓通用，**严禁仅凭 `Test*` 名字字面词或守卫测试目录路径（如 「register_test.go」 等组合根）反推 Go struct 字段、配置开关位置、API 签名或业务 RPC/Handler 实现目录**（未明文记载实现位置时直接标「知识包未记录」）。
- `[GuardTest]` `servers/forge-agent/domain/byok/model_config_test.go` (scope=`servers/forge-agent/domain/byok`)：`TestFromPBAndValidatePersonal`, `TestValidateSystemRejectsPersonalFields`, `TestValidateShapeReturnsStableSentinels`, `TestPersonalAllowsOmittedCapacity`, `TestPersonalAcceptsPlatformPoints`（信号：import）
- `[GuardTest]` `servers/forge-agent/quality/architecture_import_test.go` (scope=`servers/forge-agent/quality`)：`TestArchitectureImportBoundaries`(checks:`.go`,`*_test.go`), `TestArchitectureImportRuleScope`(checks:`trpc.app.ForgeAgent/`,`infra/textbytes`,`infra/mysql`), `TestRunInputDoesNotDependOnProtobuf`(checks:`orchestration/chat`,`orchestration/chat/input`,`git.woa.com/trpcprotocol/lightgame/forge_agent`)（信号：import）
- `[GuardTest]` `servers/forge-agent/quality/error_code_doc_test.go` (scope=`servers/forge-agent/quality`)：`TestErrorCodeDocMatchesRegistry`(checks:`ERROR_CODES.md`,`spec/errors.json`), `TestOwnedErrorsUseUnifiedConstructors`(checks:`.go`,`*_test.go`,`git.code.oa.com/trpc-go/trpc-go/errs`)（信号：import）
- `[GuardTest]` `servers/forge-agent/quality/layout_test.go` (scope=`servers/forge-agent/quality`)：`TestBusinessImplementationHardLimit`(checks:`.go`,`*_test.go`), `TestEngineDoesNotOwnConcreteAgentService`(checks:`servers/forge-agent/orchestration/chat/engine.go`)（信号：import, limit, whitelist）
- `[GuardTest]` `servers/forge-agent/quality/parameter_limit_test.go` (scope=`servers/forge-agent/quality`)：`TestFunctionParameterLimit`（`servers/forge-agent/quality/parameter_limit_test.go:16`）(checks:`.go`)（信号：import, limit, parameter）
- `[GuardTest]` `servers/forge-agent/quality/parameter_scan_test.go` (scope=`servers/forge-agent/quality`)：`TestParameterScanSkipsNestedRepositories`(checks:「owned.go」,「foreign.go」)（信号：import）
- `[GuardTest]` `servers/forge-agent/quality/schema_consistency_test.go` (scope=`servers/forge-agent/quality`)：`TestSessionTDSQLDDLMatchesFramework`(checks:「schema_tdsql.sql」,`trpc.group/trpc-go/trpc-agent-go/session/mysql`), `TestSessionSingleNodeDDLMatchesFramework`(checks:「schema.sql」,`trpc.group/trpc-go/trpc-agent-go/session/mysql`), `TestPointUsageDDLSingleSource`, `TestGoalDDLSingleSource`, `TestCheckpointDDLColumnsMatch`, `TestContextCommandTDSQLDDLMatchesHistoryFenceSchema`（信号：import）
- `[GuardTest]` `servers/forge-agent/runtime/agent/assembly_test.go` (scope=`servers/forge-agent/runtime/agent`)：`TestFabSkillAndQuestionnaireReachJS3DModel`(checks:`SKILL.md`,`skills/demo`,`AGENTS.md`), `TestBuildAgentFromContext_ExecutionSurface`(checks:`skills/demo`,`AGENTS.md`,`SKILL.md`), `TestStaticInstructionRuntimeAndTeamMemberInjection`(checks:`AGENTS.md`,`skills/demo`,`SKILL.md`), `TestScopedAgent_CompactionIsolationAndTraceRelay`(checks:`teams/member`,`teams/coordinator`), `TestToolAudienceAndVisualQA`(checks:`skills/demo`,`AGENTS.md`,`SKILL.md`), `TestMockScenes_ContractAndParallelSwitchGuard`(checks:`.agents/skills/SKILL.md`,`skills/demo`,`AGENTS.md`)（信号：import）
- `[GuardTest]` `servers/forge-agent/runtime/agent/service_test.go` (scope=`servers/forge-agent/runtime/agent`)：`TestAgentService_RoutingAndDynamicAgent`, `TestServiceCloseLifecycle`, `TestGatewayBuildReviewerAndToolPolicy`(checks:`workspace/project/file.txt`), `TestWebNativeRPCFrameworkRouting`(checks:`servers/forge-agent/trpc_go.yaml`), `TestSharedSessionPoolServesFrameworkAndCheckpoint`, `TestPrepareSessionFenceProxyMissingTable`(checks:`/forge_agent_session?parseTime=true`)（信号：LIMIT, env, import, trpc_go.yaml）
- `[GuardTest]` `servers/forge-agent/runtime/context/tokens_guard_test.go` (scope=`servers/forge-agent/runtime/context`)：`TestTokenEstimationScalesAndIsolation`, `TestProjectedTokensBoundariesAndConcurrency`(checks:`parent/child-a`,`parent/child-b`), `TestMediaTokensAndUsageFeedback`, `TestPreTurnGuardCasesAndE2E`, `TestSkipBudgetSnapshotsAndRollout`（信号：import）
- `[GuardTest]` `servers/forge-agent/runtime/modelruntime/metrics_guard_test.go` (scope=`servers/forge-agent/runtime/modelruntime`)：`TestResponseHasModelContent`, `TestConfiguredTextOverrides`, `TestOutputGuard`（信号：guard, import）
- `[GuardTest]` `servers/forge-agent/runtime/session/history_guard_test.go` (scope=`servers/forge-agent/runtime/session`)：`TestReadEventHistory`, `TestHistoryQuarantineAndRunnerResume`, `TestMediaPersistenceGuard`(checks:`data:image/jpeg;base64,/9j/4AAQ`)（信号：Limit, guard, import）
- `[GuardTest]` `servers/forge-agent/runtime/session/tdsql_guard_test.go` (scope=`servers/forge-agent/runtime/session`)：`TestTDSQLGuardKeyAndPrecheck`, `TestTDSQLScrubAndPurgeFallback`(checks:`data:image/png;base64,iVBORw0KGgo=`)（信号：guard, import）
- `[GuardTest]` `servers/forge-agent/trpc_config_files_test.go` (scope=`servers/forge-agent`)：`TestTRPCConfigLoadsFromEnv`(checks:`servers/forge-agent/trpc_go.yaml`), `TestTRPCConfigAutomaticWebTarget`(checks:`servers/forge-agent/trpc_go.yaml`)（信号：env, import, trpc_go.yaml）
- `[GuardTest]` `servers/forge-agent/trpc_env_test.go` (scope=`servers/forge-agent`)：`TestApplyTRPCDefaults`, `TestTRPCDefaultsKeysCoverConfig`(checks:`servers/forge-agent/trpc_go.yaml`)（信号：import, trpc_go.yaml）

## 6. CI 覆盖缺口与多模块静态健康度
- **缺 `go.sum` 无法直接 `go test -mod=readonly` 的 Go 子模块**：`servers/doc-sync`、`servers/wecom-bot`
- **独立 Python 测试脚本**：`.ci/test_deploy.py`、`.cursor/skills/ops-debug/scripts/test_ops_debug.py`、`servers/forge-agent/deploy/docker/local-dev/batch-run/tests/test_outline.py`、`servers/forge-agent/deploy/docker/local-dev/batch-run/tests/test_run_batch.py`、`servers/forge-agent/deploy/docker/local-dev/batch-run/tests/test_sse_parse.py`、`servers/forge-agent/tests/js-scene-assets/python/test_check_scene_contract.py`、`servers/forge-agent/tests/js-scene-assets/python/test_check_scene_resource_urls.py`、`servers/forge-agent/tests/js-scene-assets/python/test_project_tilemaps.py`、`servers/forge-agent/tests/js-scene-assets/python/test_terrain_contract.py`
- **独立 JS 校验/契约脚本**：`packages/ue-tools/tool-bundle.test.cjs`、`servers/forge-agent/capabilities/tools/visualqa/assets/vendor/spector.bundle.js`
