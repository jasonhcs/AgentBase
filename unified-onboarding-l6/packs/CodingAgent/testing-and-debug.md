# CodingAgent · 门禁、单测矩阵、CI/CD 与排错指南（V3）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 包级最小测试矩阵：[generated/test-map.json](generated/test-map.json) · 运维配置要点：[details/forge-bootstrap-config-ddl.md](details/forge-bootstrap-config-ddl.md)

## 1. 全量快测实测状态（`servers/forge-agent` 全 80 Go 包）`[Exec]`

- 实测命令：`cd servers/forge-agent && go test -mod=readonly -short -count=1 ./...`
- 实测结果（共 **564** 个测试文件：Go `319` / TS·JS `236` / Py `9`）：**63 个包 PASS** · 14 个无测文件 · **3 个包 FAIL**：
  1. **`trpc.app.ForgeAgent`（根包 `.`）**：`TestTRPCConfigAutomaticWebTarget` FAIL — `servers/forge-agent/trpc_config_files_test.go:165-166` 硬编码断言 `clients != 2`，而 `servers/forge-agent/trpc_go.yaml` 新增 `InspirationService` 后实际为 **3 个**内部 callee。
  2. **`trpc.app.ForgeAgent/quality`**：`TestFunctionParameterLimit`（`servers/forge-agent/quality/parameter_limit_test.go:16`） FAIL — `servers/forge-agent/runtime/agent/assembly.go:56` `RunProjectReview` 有 **6 个参数**（上限 `5`）。
  3. **`trpc.app.ForgeAgent/runtime/agent`**：`TestNativeUIFinishRepairsAtMostOnceAndNeverGuardsExistingTurns` 与 `TestNativeUIFinishRunnerDispatchesSyntheticFeedbackAndRepair` FAIL — `servers/forge-agent/runtime/agent/native_ui_finish_test.go:41`、`servers/forge-agent/runtime/agent/native_ui_finish_test.go:75`、`servers/forge-agent/runtime/agent/native_ui_finish_test.go:79`、`servers/forge-agent/runtime/agent/native_ui_finish_test.go:140-142` mock `uiFinishSandbox` 预期 `calls==1` 实际触发 `2` 次 `RunProgram`。

## 2. `servers/forge-agent/quality/` 5 个核心门禁测试（共 7 文件）`[Exec][Read]`

| 文件 | 强制规则 | 实测范围 / 盲区 |
|---|---|---|
| `servers/forge-agent/quality/architecture_import_test.go` | 6+2 单向 DAG（无白名单）+ 50 条精确子包禁令（含 `orchestration/chat` 禁引 `runtime/agent`、`domain/sse` 与 protobuf `forge_agent`；`infra/mysql` 禁引框架 `storage/`） | 漏约束 `sandbox/adapter`、`api/httpsse` 仅禁 `capabilities/artexpert` |
| `servers/forge-agent/quality/layout_test.go` | `TestBusinessImplementationHardLimit`：`api`–`platform` 6 业务层非 `*_test.go` 硬上限 **1,000 行**（软 600）；`TestEngineDoesNotOwnConcreteAgentService`：`Engine` 禁含 `AgentService` | 仅扫 6 业务层，不扫 `domain`/`infra`/`quality`/根；无末尾换行少算 1 行 |
| `servers/forge-agent/quality/parameter_limit_test.go` | `TestFunctionParameterLimit`（`servers/forge-agent/quality/parameter_limit_test.go:16`）：扫**全 monorepo** 所有 `.go`（含 `*_test.go`，跳过 `vendor`/`node_modules`/`.` 与嵌套 `.git`），每函数 ≤ **5 参**（不含 receiver） | 不查 `*ast.FuncLit` 与 `interface` 方法 |
| `servers/forge-agent/quality/error_code_doc_test.go` | 禁 `fmt.Errorf`/`errors.New`/`trpc errs.{New,Newf}`；禁 `errorcode.Errorf` `%w` 与嵌套包装；`spec/errors.json` ↔ `ERROR_CODES.md` 对齐 | 漏跳 `node_modules`/`.`；不查 JSON 内部撞码；漏检 `errors.Join` |
| `servers/forge-agent/quality/schema_consistency_test.go` | 6 组 DDL 一致性测试：生产 `deploy/sql/` ↔ 离线 `01~04-*.sql` ↔ 框架 `session/mysql`；强验 `checkpoint`/`context_command` 含 `shardkey=user_id` | 无框架缓存时 `t.Skipf` **fail-open** 跳过 |
| `servers/forge-agent/quality/parameter_scan_test.go` / `servers/forge-agent/quality/doc.go` | 子仓跳过夹具 / 包注释 | `servers/forge-agent/quality/doc.go` 误称全测试均扫全仓 |

## 3. CI/CD、OCI 坑点与 BCS 子模块覆写 Tag `[Read]`

- **`.orange-ci.yml`（个人/分支与 `auto-evolve/**`）**：`forge-agent` 远程 include `coding-agent-ci` master（14 文件），`auto-evolve` 走本地 `servers/auto-evolve/ci/pipeline.yml`。**实踩红线（`.orange-ci.yml:25-48`）**：最多 include **50** 文件且**不能 include submodule**；跨文件禁 YAML 锚点 `&`/`<<:`，必须用 `!reference`；**`ifNewBranch` 与 `ifModify` 不能混写在同一条 pipeline**（不按“或”执行）；`merged` 取**目标分支（`master`）**配置；`branch.delete` 不能挂在 `master:` 下。
- **`.ci/templates/bcs.yaml` + `.ci/scripts/prepare.sh`（正式 BCS/Helm 发布）**：`Build → Diff → Check-in(条件) → Upgrade`（`HELM_TIMEOUT=6m`，`SKIP_WAIT=true`，mutex 5/20m，`IMAGE_EXISTS==true` 跳过构建）。当通过 `CONTEXT_BRANCH`/`CONTEXT_COMMIT` 或 `CONTEXT_SDK_*` 覆盖子模块时，`.ci/scripts/prepare.sh:14-21` 对排序后的 `MODULE_REFS` 取 SHA-256 前 12 位生成 **`<commit[:9]>-<sha256[:12]>`** 镜像 Tag。
- **废弃/陷阱**：`.ci/deploy.yaml` 已停用，`.ci/test_deploy.py` 已失效；`.ci/scripts/lib.sh:11-24` `image_exists()` 对网络/401/5xx fail-open 返 `false` 触发重编。

## 4. 可观测（Galileo / Langfuse / CLS / Rainbow）与本地排错 `[Read]`

- **Galileo 三必配要点（`servers/forge-agent/trpc_go.yaml:50-69`、`servers/forge-agent/trpc_go.yaml:147-148`、`servers/forge-agent/trpc_go.yaml:168-196`）**：① 远程日志须在 `plugins.log.default` 显式加 `writer: galileo`；② 链路采样须配 `config.version: 1`（`>0`）防止被远端默认 `0.0001` 覆盖本地 `fraction: 1`/`deferred_sample_slow_duration_ms: 1000`/`disable_trace_body: true`；③ 持续剖析依赖标准 `/debug/pprof/*` 与默认 `ADMIN_PORT=9028`，`write_timeout: 60000` 为 30s CPU profile 留 1 倍余量，生产置 `0` 经 `WithSkipServe` 关闭 pprof。另有 5 个 Monitor（`forge_agent_{agent,context,sandbox,skill,moderation}`，采样 `30s`）。
- **Rainbow 七彩石（`servers/forge-agent/trpc_go.yaml:152-166`、`servers/forge-agent/infra/config/loader.go:49-97`）**：开启 **`is_remote: true`** 使多副本模型准入补拉 `RefreshModelConfig`（`3s` 超时 / `1s` 频控）绕过本地滞后 Watch 缓存直拉服务端；启动 `config.Get()` fail-fast 并注册 `RegisterReloadPreparation(agentSvc.PrepareSystemModelAdditions)` 与 `telemetryCtrl.ApplyConfig` 热更钩子。
- **Langfuse + CLS 双写隔离与语义修正**：进程内回环 OTLP `exportDispatcher` 异步扇出至独立 sink 池（`2` worker / 队列 `64` / `64MiB` / `10s` 超时 / 满队丢弃 fail-open / `retireSinkDrainWindow=10s`），支持七彩石热更启停单 sink 不重建 `TracerProvider`。`servers/forge-agent/infra/telemetry/langfuse/cls_transform.go:152-210` 做关键适配：① 清除应用根 span `ParentSpanId` 防孤儿节点；② 互同步 `langfuse.observation.level=ERROR` ↔ OTLP `STATUS_CODE_ERROR`；③ 折回 `input_cached`/`input_cache_read`/`input_cache_creation` 到 `usage_details.input` 并补 `total`，镜像 `session.id`/`user.id`/`completion_start_time`。
- **本地启停与工具**：`scripts/run_forge_agent.sh`（默认 4 端口含旧 `18003`，`SIGTERM→15s→SIGKILL`）；`.ps1` 已损坏；`scripts/ci/gdp-cli/`（token 缓存 `$HOME/.cache/gdp-cli/token.json`）；线上探针 `ANY /forge_agent/probe`（`PROBE_MARKER.txt`）与 `GET /forge_agent/gm/config`。
