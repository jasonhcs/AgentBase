# CodingAgent (`/data/project/CodingAgent`) · Agent 快速接入总入口（V3）

> `last_verified_commit`: `d02804e7c7ee8c5b46cfb033d7bd811efe952b7f` (`2026-12-24`)  
> `source_repo`: `/data/project/CodingAgent`（只读摸底产物，不修改原仓）  
> `scale`: 2,344 受管文件 · ~44.3 万行文本 · 564 测试文件（Go 319 / TS·JS 236 / Py 9）`[Script]`

## 单任务极速检索协议（V3.1 · 硬预算 ≤5 次 read_file）

> **硬性读取预算（单任务总计 ≤5 次 `read_file`，绝对硬上限 ≤6 次，严禁二次排除性翻找）**：① 读本页（第 1 次）→ ② 单次读完 [generated/index.json](generated/index.json)（第 2 次，信任全包 `doc_toc` 与倒排桶）→ ③ 仅精读直接命中的 **2–3 份最高相关文档**（第 3–5 次；查 `.cursor/rules`、服务 YAML 端口/超时/Filter/Profile、守卫单测与 CI 差异直接读单读摘要 [details/auto-explicit-truths.md](details/auto-explicit-truths.md)，**读过它后严禁重复打开 `generated/explicit-truths.json`**）→ ④ **到达第 5–6 次 `read_file` 必须立即停手输出（即使任务横跨 3–4 个子系统，第 6 次读取后也绝不继续追读次要文件或 JSON）**：凡未在已读文档出现的子项直接标 `【知识包未记录】`，**严禁再开 `invariants.md` / `decisions-index.md` / `hotspots-and-risks.md` / 其他 `generated/*.json` 做反向排除确认**；跨仓直看 [../cross-repo-contracts.md](../cross-repo-contracts.md)。
> **零误推与零幻觉铁律**：① `[Script]` 实抽服务 YAML（`auto-explicit-truths.md` §2）优先于手写摘要；单服务配置与 `[GuardTest]` 仅作用于所在单服务/包，**严禁跨服务泛化**；② `.cursor/rules/*.mdc` 工程规范**不等价于**静态门禁脚本 Check（**严禁把 `.mdc` 人工禁用项拼接入门禁脚本检查清单的括号举例中**），且其内嵌调用伪代码凡标 `⚠️源仓.mdc漂移` 一律禁照搬调用；③ **严禁凭裸 `Test*` 函数名字面词反推或编造 Go struct 字段、配置开关位置、API 签名或业务实现目录**；④ **命令参数保真**：仅输出知识包明文记载完整参数的命令，**严禁删减已知 flag 臆造写命令**，缺必填参数标 `【写命令必填参数未覆盖】`。

## 一句话定位与技术栈

**CodingAgent** 是 `Craft Web (LightGameAI)` 的 AI 执行与平台支撑单仓：核心运行服务为 **`servers/forge-agent`**（Go 1.24.1 模块 `trpc.app.ForgeAgent`，80 个内部包，**纯 V3 无状态 6+2 单向分层架构 + 腾讯云 AGS 容器沙箱 + COS V2 CAS 快照**），另含 8 个兄弟/运维服务与 2 个 Git 子模块（`team_agent_context`、`team_agent_context_sdk`）。

- **引擎维护边界**：仅维护 `js`（JS2D）与 `js3d`（含 `mobile/*` 7 个移动上下文 profile）；`ue` / `godot` 与 `packages/ue-tools` 已废弃停维。
- **跨仓边界**：5 个 HMAC 签名域 HTTP + Redis Streams 衔接 `LightGameAI` `chathost`；出站 `mainserver` 走 HTTP `:8082 /internal/forge-toolbox/*` 与原生 tRPC `:8083`（`PointService`/`ModerationService`/`InspirationService`）。

## 顶层目录语义

| 目录 | 定位 | 关键约束 |
|---|---|---|
| `servers/forge-agent/` | 核心运行时（1,053 文件 / 213k LOC / 80 Go 包） | 6+2 DAG：`api → orchestration → runtime → capabilities → sandbox → platform → infra → domain` |
| `servers/forge-agent/static/` | 2 个 Git 子模块（`team_agent_context`、`team_agent_context_sdk`） | 均跟踪 `master`；主仓不能代交子模块内容 |
| `servers/forge-agent/internal/` | `inspirationpb` / `moderationpb` / `platformpointspb` | 由 `LightGameAI` `backend/proto` 同步生成，**勿手改** |
| `servers/forge-agent/quality/` | 7 个 AST/Schema 门禁文件 | ⚠️ **当前 HEAD 3 个包单测失败**（`quality` + 根包 `.` + `runtime/agent`） |
| `servers/{auto-evolve-new,auto-evolve,sre-dashboard,token-usage-dashboard,wecom-bot,doc-sync,temporal,memory}` | 8 个进化/运维/基础设施兄弟服务 | 详见 [details/sibling-services-ci.md](details/sibling-services-ci.md) |
| `spec/errors.json` | 全局错误码权威源（**142 条**，`70002–70507`，0 撞码） | 与 `docs/ERROR_CODES.md` 142/142 对齐 |
| `packages/ue-tools/` | 旧 UE 工具归档（已停维） | 当前 `master` 下 8 条文档链接断链 |
| `.ci/` / `.orange-ci.yml` / `scripts/` | 蓝盾 BCS V11、外部 `coding-agent-ci`、本地启停与 `gdp-cli` | ⚠️ `deploy.yaml` 已停用、`test_deploy.py` 已失效、`run_forge_agent.ps1` 断链 |

## 常用命令（可复制执行）

| 场景 | 命令 |
|---|---|
| `forge-agent` 构建（发布版 / 内嵌热更版） | `cd /data/project/CodingAgent/servers/forge-agent && go build -o /tmp/fa . && go build -tags embedstatic -o /tmp/fa-embed .` |
| 快速单测（全 80 包，约 45s） | `cd /data/project/CodingAgent/servers/forge-agent && go test -mod=readonly -short -count=1 ./...` |
| 架构与质量门禁 | `cd /data/project/CodingAgent/servers/forge-agent && go test -mod=readonly -count=1 ./quality/...` |
| 根 Makefile 转发 | `make dev\|dev2\|devspace\|align\|build\|build-linux\|sync\|upload-context\|hotreload\|run\|help\|ensure-go` |
| 本地启停 `forge-agent` | `./scripts/run_forge_agent.sh`（Linux/macOS；`.ps1` 在当前 `master` 已损坏） |

## 硬红线（Hard Guardrails）

1. **严禁复活废弃架构**：禁引入 `packages/agent-cli`、`agent-core`、`cliruntime`、`agentstate` 或 CFS 共享盘挂载。
2. **6+2 单向 DAG 与特例禁令**：`quality/architecture_import_test.go` 强制（含 `orchestration/chat` 禁引 `runtime/agent`/`domain/sse`/pb）；业务层禁 `fmt.Errorf`/`errors.New`/`trpc errs.{New,Newf}`，必用 `infra/errorcode`。
3. **文件与参数上限**：`api`–`platform` 6 层生产 `.go` ≤ **1,000 行**；全仓函数参数 ≤ **5 个**（HEAD 当前已破戒 1 处）。
4. **跨仓 N / N-1 两段式兼容**：与 `LightGameAI` 联调/发布时，禁一步删除或改义在用路由、字段、错误码；`trpc_go.yaml` 禁写 `${VAR:-default}` 与 `callee_metadata`。
5. **沙箱与子模块纪律**：工具访问平台必经 `platform_proxy.go` 白名单；子模块须先提交推送再更新主仓 gitlink；提交末行独占 `--story={story_id} {description}`。

## 按任务路由（渐进式披露）

> 来源标记：`[Script]` 脚本确定性抽取 · `[Exec]` 实测命令验证 · `[Read]` 源码直读 · `[Infer]` 静态推断。

| 想做什么 / 回答什么问题 | 只读这份文件 |
|---|---|
| 全局拓扑、6+2 DAG、80 包影响半径、出站双通路、3 协议端口与兄弟服务 | [architecture.md](architecture.md) · [generated/dep-graph.json](generated/dep-graph.json) |
| 22 张 MySQL/TDSQL 表与分片约束、Redis Keys、COS CAS、142 错误码与 HTTP 映射 | [data-model.md](data-model.md) |
| Web V2 Run/Steer/Cancel/Preview/Goal/AGS/Retry/VisualQA/MCP/审核/积分主链路 | [core-flows.md](core-flows.md) |
| 系统不变量、并发锁序、门禁规则与切斯特顿栅栏 | [invariants.md](invariants.md) |
| 常见改动配方（错误码/接口/代理/工具/DDL/子模块/`trpc_go.yaml`/优雅停机） | [change-recipes.md](change-recipes.md) |
| 80 包单测实测状态、`quality/` 门禁、CI/CD、Galileo/Rainbow、本地启动排错 | [testing-and-debug.md](testing-and-debug.md) · [generated/test-map.json](generated/test-map.json) |
| Git 热点、已证实 P0/P1 缺陷、HEAD 3 处单测红灯与文档漂移表 | [hotspots-and-risks.md](hotspots-and-risks.md) · [generated/findings.json](generated/findings.json) |
| ADR 浓缩约束与 3 次真实 Revert 教训 | [decisions-index.md](decisions-index.md) |
| **无损细节附录**（启动/配置/DDL · API/HMAC/代理/Goal/审核 · Runtime/Sandbox/Infra · 兄弟服务/CI） | [details/forge-bootstrap-config-ddl.md](details/forge-bootstrap-config-ddl.md) · [details/forge-api-orchestration.md](details/forge-api-orchestration.md) · [details/forge-runtime-sandbox-infra.md](details/forge-runtime-sandbox-infra.md) · [details/sibling-services-ci.md](details/sibling-services-ci.md) |
| 显性规范（`.cursor/rules`）、服务 YAML、守卫单测与 CI 覆盖（单读摘要） | [details/auto-explicit-truths.md](details/auto-explicit-truths.md) · [generated/explicit-truths.json](generated/explicit-truths.json) |
| 跨仓联合对账与机器可读 JSON 账本 | [../cross-repo-contracts.md](../cross-repo-contracts.md) · [generated/index.json](generated/index.json) · [generated/forge-inventory.json](generated/forge-inventory.json) · [generated/errors-inventory.json](generated/errors-inventory.json) · [generated/repo-map.json](generated/repo-map.json) · [generated/hotspots.json](generated/hotspots.json) · [generated/services-ci-inventory.json](generated/services-ci-inventory.json) |
