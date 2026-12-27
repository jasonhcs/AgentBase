# CodingAgent · 热点地图、已证实缺陷与文档漂移清单（V3）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 完整热点：[generated/hotspots.json](generated/hotspots.json) · **自失效源码指纹探针**：[generated/findings.json](generated/findings.json)（历史工具 verify_pack.py 每次拉代码自动核验 `STILL_PRESENT` / `NEEDS_REVERIFY`）。

## 1. 活跃生产代码热点 Top 10 `[Script]`

| # | 分数 | 提交/修复 | 行数 | 文件 |
|---|---|---|---|---|
| 1 | 2098.3 | 47 / 28 | 947 | `servers/forge-agent/orchestration/webv2/orchestrator.go` |
| 2 | 725.3 | 30 / 15 | 699 | `servers/forge-agent/orchestration/webv2/chat_driver.go` |
| 3 | 463.9 | 24 / 11 | 941 | `servers/forge-agent/sandbox/cloudsandbox/ags_executor.go` |
| 4 | 406.7 | 23 / 10 | 885 | `servers/forge-agent/orchestration/chat/run.go` |
| 5 | 349.7 | 20 / 10 | 820 | `servers/forge-agent/sandbox/cloudsandbox/ags_ops.go` |
| 6 | 258.7 | 17 / 10 | 344 | `servers/forge-agent/sandbox/cloudsandbox/types.go` |
| 7 | 221.0 | 22 / 6 | 325 | `servers/forge-agent/api/webv2/handler.go` |
| 8 | 217.4 | 13 / 10 | 613 | `servers/forge-agent/orchestration/chat/web_conv_state.go` |
| 9 | 182.4 | 14 / 7 | 786 | `servers/forge-agent/orchestration/chat/engine.go` |
| 10 | 180.0 | 12 / 9 | 533 | `servers/forge-agent/sandbox/cloudsandbox/gates_archive.go` |

> 警戒线：`servers/forge-agent/capabilities/tools/visualqa/tool.go` 已达 **999 行**（距 `servers/forge-agent/quality/layout_test.go` 1,000 行硬上限仅差 1 行）。

## 2. 已证实缺陷清单（按严重度排序，均带 `generated/findings.json` 指纹）

### 🔴 P0 / 阻断、HEAD 实测红灯（3 处）与必然故障

| 编号 | 位置（相对 `servers/forge-agent/` 或仓库根） | 问题与影响 |
|---|---|---|
| **B-01** | `servers/forge-agent/runtime/agent/assembly.go:56` `[Exec]` | **历史门禁报告 FAIL**：`RunProjectReview` 有 **6 个参数**，突破 `TestFunctionParameterLimit`（`servers/forge-agent/quality/parameter_limit_test.go:16`）（上限 5）。 |
| **B-02** | `servers/forge-agent/trpc_config_files_test.go:165-166` `[Exec]` | **历史根包单测报告 FAIL**：`TestTRPCConfigAutomaticWebTarget` 硬编码 `clients != 2`，`servers/forge-agent/trpc_go.yaml` 新增 `InspirationService` 后实际为 **3 个** callee。 |
| **B-03** | `servers/forge-agent/runtime/agent/native_ui_finish_test.go:41`、`servers/forge-agent/runtime/agent/native_ui_finish_test.go:75`、`servers/forge-agent/runtime/agent/native_ui_finish_test.go:79`、`servers/forge-agent/runtime/agent/native_ui_finish_test.go:140-142` `[Exec]` | **HEAD 单测 FAIL**：`TestNativeUIFinishRepairsAtMostOnceAndNeverGuardsExistingTurns` 与 `TestNativeUIFinishRunnerDispatchesSyntheticFeedbackAndRepair` 均失败（mock `uiFinishSandbox` 期望 `calls==1`，实际触发 2 次）。 |
| **B-04** | `servers/forge-agent/orchestration/goal/service.go:580-581` + `servers/forge-agent/orchestration/goal/store/goal.go:330-332` `[Read]` | **必现 nil pointer panic**：`Worker.Progress("update_goal_plan")` 调 `UpdatePlan`，后者恒返 `(nil, ErrGoalInvalidInput)`，`servers/forge-agent/orchestration/goal/service.go:581` 直接解引用 `plan.Revision`。 |
| **B-05** | `servers/forge-agent/api/httpsse/handlers.go:148` + `servers/forge-agent/infra/errorcode/error.go:51-64` `[Read]` | **写 200 OK 后必返非 nil 错误**：`HandleReloadContext` 调 `WithCause(ErrProtocolInvalid, nil)`，`WithCause` 不判 `cause==nil`。 |
| **B-06** | `servers/forge-agent/capabilities/tools/aigc_status_runner.go:193-203` + `servers/forge-agent/capabilities/tools/aigc_submit.go:162-193` `[Read]` | **历史重复提交风险，当前已改**。`Poll` 内 `readFileExact` 读取失败再查 `Exists`，只有确认不存在才允许按账本缺失处理，错误路径需保留。 |
| **B-07** | `servers/forge-agent/orchestration/webv2/platform_proxy.go:232` `[Read]` | **HPP 越权风险**：`parsedQ.Get("conversation_id") != convID` 仅校验首个同名参数，下游取末值可绕过归属校验。 |
| **B-08** | `scripts/run_forge_agent.ps1:130-135` `[Read]` | **Windows 启动脚本必崩**：依赖已删 「packages/agent-cli/scripts/build-local.mjs」。 |
| **B-09** | `servers/sre-dashboard/server/src/index.ts:20-21`、`servers/sre-dashboard/server/src/index.ts:45` `[Read]` | **`/health` 报错永久冻结**：`buildDegradedServer` 按值传 `bootError.message`，失败后永显 `"starting: loading rainbow config"`。 |
| **B-10** | `.ci/test_deploy.py:18`、`.ci/test_deploy.py:198`、`.ci/test_deploy.py:299` `[Read]` | **CI 单测失效**：仍测已停用 `.ci/deploy.yaml` 并引用不存在的 stage。 |

### 🟡 P1 / 高中危（逻辑缺陷、Panic、锁内 I/O、死锁、SSRF、停机冲突与卫生）

| 编号 | 位置 | 问题与影响 |
|---|---|---|
| **R-01** | `servers/forge-agent/sandbox/cloudsandbox/gates_archive.go:197-220` `[Read]` | **参数未使用 Bug**：`ValidateWriteGateWithBaseline` 加载 「legacy_base64_baseline.json」 传给 `validateFileGate`，但后者完全未使用 `baseline` 参数，仍一刀切按 `lim.MaxRegularFileBytes` 校验。 |
| **R-02** | `servers/forge-agent/api/webv2_wire.go:223-229` + `servers/forge-agent/orchestration/webv2/orchestrator_lifecycle.go:43-61` `[Read]` | **优雅停机冲突**：`servers/forge-agent/trpc_go.yaml` 设 `max_close_wait_time=36060s`，但 `OnShutdown` 硬编码 `20s`，`Orchestrator.Shutdown` **`15s` 即强杀**所有在途 Web V2 run（且 `<-wgDone` 无上限阻塞）。 |
| **R-03** | `servers/forge-agent/sandbox/cloudsandbox/net_guard.go:28-60` + `servers/forge-agent/capabilities/websearch/wsa.go:37` `[Read]` | **SSRF 弱防护**：`ValidateOutboundURL` 对 DNS 报错 **fail-open**（直接 `return nil`），`isBlockedOutboundIP` 仅拦 link-local/multicast/unspecified，漏拦 RFC1918/loopback/CGNAT/ULA；`servers/forge-agent/capabilities/websearch/wsa.go` 携 Bearer 未禁重定向（对比 `servers/forge-agent/orchestration/chat/engine.go:60-92` `trustedWebImageHTTPClient` 为严格 DNS fail-closed + 禁 CGNAT `100.64.0.0/10` + 禁重定向 + TLS≥1.2 + 10s/20MiB）。 |
| **R-04** | `servers/forge-agent/orchestration/goal/store/work_item.go:78`、`servers/forge-agent/orchestration/goal/store/work_item.go:95-102` + `servers/forge-agent/orchestration/chat/history_fence.go:134-149` `[Read]` | **AB-BA 死锁**：`ClaimWorkItem` 用 `inTx`（未走 `inLeaseTx` 1213 重试）且与 `lockGoalItemTx` 锁序相反；`fencedSessionForker.Fork` 未排序加锁。 |
| **R-05** | `servers/forge-agent/orchestration/webv2/orchestrator.go:279-314`、`servers/forge-agent/orchestration/webv2/orchestrator.go:341-347`、`servers/forge-agent/orchestration/webv2/orchestrator.go:951-954` + `servers/forge-agent/orchestration/webv2/steer_tracker.go:242-261` `[Read]` | **锁内网络/DB I/O**：持 `o.mu` 调 Redis；持 `steerMu` 调无超时 Redis；持 `steerTracker.mu` 跑 MySQL `inTx`。 |
| **R-06** | `servers/forge-agent/runtime/context/request_budget.go:625` + `servers/forge-agent/runtime/context/checkpoint/store.go:440`、`servers/forge-agent/runtime/context/checkpoint/store.go:480-503` `[Read]` | 64 分片锁退化为 `UserID[0]%64`；`List` 跳过 `sessionID` 校验；`cleanupLoop` 用单个 3s ctx 串行扫删 500 用户。 |
| **R-07** | `servers/forge-agent/infra/config/context.go:29-46` vs `224-247` + `servers/forge-agent/runtime/modelruntime/rate_limit.go:43-48` + `servers/forge-agent/runtime/modelruntime/gif_recovery.go:213-224` `[Read]` | `setDefaults()` 与 `Resolved()` 默认值漂移；`429003` 仅在 `io.EOF` 解析；>8KiB 400 体跳过 GIF 修复。 |
| **R-08** | `servers/wecom-bot/wecom-assist-bot` + `gpd.openapi.json` + `servers/auto-evolve/ci/pipeline.yml:21` `[Script]` | 入库 **63.3 MB 未 strip ELF** 与 **478 KB `gpd.openapi.json`**；`auto-evolve` CI 用 `golang:1.21` 低于 `forge-agent` `1.24.1`。 |
| **R-09** | `servers/forge-agent/infra/mysql/schema.go:86` + `.ci/scripts/lib.sh:11-24` + `.ci/templates/bcs.yaml:162-166` `[Read]` | `lock_wait_timeout=5` 未 `defer` 复位；`image_exists()` fail-open；BCS 单引号内插密钥有注入风险。 |
| **R-10** | `servers/forge-agent/runtime/agent/guards_delivery.go:534-536`、`servers/forge-agent/runtime/agent/guards_delivery.go:641-644` + `servers/forge-agent/runtime/agent/goal_experts.go:240-241` + `servers/forge-agent/runtime/agent/model_routing.go:235` `[Read]` | 4 处 nil/越界 Panic 隐患；`servers/forge-agent/sandbox/cloudsandbox/ags_ops.go:492` 吞错、`servers/forge-agent/sandbox/cloudsandbox/ags_executor.go:469` 漏淘汰 `NotFound`/`Internal`/EOF；`servers/forge-agent/runtime/modelruntime/web_retry.go:516` v2/v3 不钳制 HTTP-date `Retry-After`；`servers/forge-agent/orchestration/chat/run.go:614` 取消后 `for range raw` 无超时。 |

## 3. 文档 / 注释与代码漂移表

| 位置 | 过期声称 | 真实事实 |
|---|---|---|
| `servers/forge-agent/main.go:3-7`、`servers/forge-agent/main.go:99` | “四协议”含 `a2a:18003` 与旧包 `logic/chat` | 仅 **3 协议**（`18000`/`18001`/`18002`），无 A2A |
| `deploy/docker/release/Dockerfile:10-11` | `-conf` 按环境取不同 `trpc_go_*.yaml`，见 `.ci/deploy.yaml` | 与同文件第 59–64 行“框架配置只有唯一一份 `servers/forge-agent/trpc_go.yaml`”自相矛盾 |
| `scripts/run_forge_agent.sh:26`、`scripts/run_forge_agent.sh:177` | 端口含 `A2A_PORT=18003`；`deploy/docker/*` 含 `PLAYWRIGHT_VERSION` | 无 18003 监听；`deploy/docker/` 零出现 `PLAYWRIGHT_VERSION` |
| `servers/forge-agent/AGENTS.md:11`、`servers/forge-agent/AGENTS.md:14`、`servers/forge-agent/AGENTS.md:15`、`servers/forge-agent/AGENTS.md:27`、`servers/forge-agent/AGENTS.md:44` | 含 `venus_recon`；漏列 `platformpoints`/`qa`/`inspirationpb`/`platformpointspb` | 无 `venus_recon` 包（现为 `VenusResponseMiddleware`）；实际 3/12/3 子包 |
| `servers/forge-agent/docs/CONTEXT_MANAGEMENT.md:231`、`servers/forge-agent/docs/CONTEXT_MANAGEMENT.md:184` | 内存反馈上限 `1,024`；旧路径 `logic/context/*` | 源码 `servers/forge-agent/runtime/context/manager.go:31` 实为 **`8,192`**；已迁 `runtime/context/` |
| `servers/forge-agent/docs/WEB_CONTEXT_COMMANDS.md:8` vs `servers/forge-agent/docs/WEB_CONTEXT_COMMANDS.md:32` | `X-Web-Run-Claim` vs `X-Web-Context-Claim` | 同文档自相矛盾 |
| `.orange-ci.yml:4-20` & 隔离历史 `packages/ue-tools/README.md` | 剧本在 `servers/forge-agent/ci/`；引 `../agent-cli/*` | 剧本外迁 `coding-agent-ci`；`ue-tools` 8 条链接断链 |
| `servers/{temporal,auto-evolve-new,auto-evolve,token-usage-dashboard}/README.md` | ns 混写 / `:3100` / 旧目录 / 占位值 | 实际 ns=`auto-evolve` / `:3000` / `autoevolve` / 已填真实 AppID |
