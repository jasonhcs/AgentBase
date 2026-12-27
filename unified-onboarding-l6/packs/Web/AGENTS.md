# Craft Web (`/data/project/Web`) · Agent 快速接入总入口（V3）

> `last_verified_commit`: `410dab617fdca8c8e14f346a0f2b4a0ba0406a09` (`2026-12-24`)  
> `source_repo`: `/data/project/Web`（本目录为只读摸底产物，不修改原仓）  
> `scale`: 6,319 受管文件 · ~138.7 万行文本 · 223 个后端 Go 包 · 1,725 测试文件（Go 1,178 / FE 535 / Py 12）

## 单任务极速检索协议（V3.1 · 硬预算 ≤5 次 read_file）

> **硬性读取预算（单任务总计 ≤5 次 `read_file`，绝对硬上限 ≤6 次，严禁二次排除性翻找）**：① 读本页（第 1 次）→ ② 单次读完 [generated/index.json](generated/index.json)（第 2 次，信任全包 `doc_toc` 与倒排桶）→ ③ 仅精读直接命中的 **2–3 份最高相关文档**（第 3–5 次；查 `.cursor/rules`、服务 YAML 端口/超时/Filter/Profile、`config/*.go`、守卫单测与 CI 差异直接读单读摘要 [details/auto-explicit-truths.md](details/auto-explicit-truths.md)，**读过它后严禁重复打开 `generated/explicit-truths.json`**）→ ④ **到达第 5–6 次 `read_file` 必须立即停手输出（即使任务横跨 3–4 个子系统，第 6 次读取后也绝不继续追读次要文件或 JSON）**：凡未在已读文档出现的子项直接标 `【知识包未记录】`，**严禁再开 `invariants.md` / `decisions-index.md` / `hotspots-and-risks.md` / 其他 `generated/*.json` 做反向排除确认**；跨仓直看 [../cross-repo-contracts.md](../cross-repo-contracts.md)。
> **零误推与零幻觉铁律**：① `[Script]` 实抽服务 YAML（`auto-explicit-truths.md` §2）优先于手写摘要；单服务配置（如 `profile_types`）与 `[GuardTest]` 仅作用于所在单服务/包，**严禁跨服务泛化**；② `.cursor/rules/*.mdc` 工程规范**不等价于**静态门禁脚本 Check（**严禁把 `.mdc` 人工禁用项拼接入门禁脚本 Check 列表的括号举例中**，静态脚本硬编码名单以 `auto-explicit-truths.md` §5 为准），且其内嵌调用伪代码可能漂移（凡标 `⚠️源仓.mdc漂移` 或未核实的方法签名一律禁照搬调用）；③ **严禁凭裸 `Test*` 函数名字面词（如 OptIn/Config/Flags）反推或编造 Go struct 字段、配置开关位置、API 签名或业务实现目录**；④ **命令参数保真**：仅输出知识包明文记载完整参数的命令，**严禁删减 `--check` 等已知 flag 臆造写命令**，缺必填参数标 `【写命令必填参数未覆盖】`。

## 一句话定位与技术栈

**Craft Web（LightGameAI）** 是 AI 游戏创作平台多端全栈单仓：对外提供创作工作台（聊天 + 右侧预览/场景/界面/参数/资源/文档页签）、社区游玩、创作者中心与 `/ops` 运营后台；后端为 **11 个 Go 1.24（tRPC-Go v0.23）二进制入口**（8 默认常驻 + 1 按需 + 2 迁移工具），前端为 **Vue 3.5 + TypeScript 5.9 + Pinia 3 + Vite 7（pnpm 10.34.5）**，外加 iOS/Android WebView 原生壳与 JS 联机 Dedicated Server 壳。

- **仅维护引擎**：`js2d`（代码内 `EngineJS`/`js`）与 `js3d`（含移动端 H5、手机分支文游、微信小游戏转换、JS 联机 DS `js-ds-shell`）。**UE / Godot 已废弃停维**。
- **跨仓边界**：Agent 执行核心 `forge-agent`（LLM 循环、上下文状态、AGS 容器沙箱、COS V2 CAS 快照）与 `team_agent_context` 位于**独立 CodingAgent 仓库**；本仓 `backend/app/chathost` 是**纯 Go 无状态 Web BFF**（零 Node / 零 `agent-cli` / 零 CFS）。

## 顶层目录语义

| 目录 | 定位 | 关键约束 |
|---|---|---|
| `backend/app/` | 11 个 Go 入口（含 `ingame/ingamemigrate`） | 仅 `mainserver` / `chathost` / `gateway` 等 7 个走 `serverkit.Run`；`webapi` / `aigc` / `migrate` / `ingamemigrate` 不走 |
| `backend/biz/` | 共享业务层（`models`/`repository`/`service`/`aigcsubmit`/`aigctask`/`queuecatalog`/`agenttoolbox`/`errcode`/`httputil`） | 依赖单向：`工作流 → 实体/能力 → repository`；禁止实体 service 互调 |
| `backend/component/` | 基础设施与上游 client（`db`/`redis`/`cos`/`httpx`/`identity`/`agentserver`/`chattask`/`websocket`/`healthsystem` 等） | **严禁依赖 `biz/`** |
| `backend/proto/` | tRPC/protobuf 定义 | **仅提交 5 个 `.proto`**（`aigc`/`inspiration`/`mainserver`/`moderation`/`points`）；勿手改 `*.pb.go`/`*.trpc.go`；盘上另存 6 个旧生成残留目录 |
| `backend/config/` | `config.go` + 七彩石加载（`common/app.yaml`、`common/aigc.yaml`、`gamemeta/*.csv`） | AIGC 凭据与队列只认 `aigc.yaml` |
| `backend/game/js-ds-shell/` | InGame DSSDK 上的 Node >=22 + Colyseus JS DS 壳 | 一局一进程，浏览器经 Gateway `/api/ds-proxy` 连接 |
| `frontend/src/` | 公网主站 + `/creator` + `/creator-center` + `/ops`（同 Vite 工程） | 单向分层 + 零循环依赖（`verify-parity-contracts.mjs` Check 8/9 强制） |
| `frontend-docs-page/` | 独立设计系统文档站（端口 5199） | **改 `frontend/` 时勿读它**；其构建产物清空覆盖 `docs/frontend-styles/` |
| `ios/` / `android/` | WKWebView / 系统 WebView 原生壳 | 接 MSDKPIX 登录；登录态仅存 Web Cookie |
| `tools/fbx-tools/` / `tools/js3dfx-cli/` | C++17 六视图/GIF/GLB 工具；Node 粒子合成 CLI | 无 GPU/Blender；GLB 强制 `--embedded-textures-only` |
| `client/` | 本地运行配置/软链目录（非源码） | `web-src` 软链指向 `frontend/src` |
| `script/` / `.ci/` | 静态门禁、增量单测与蓝盾流水线 | `verify-parity-contracts.mjs` 实际执行 **Check 1–11** |
| `docs/` | 专题协议文档（`docs/frontend-styles/` 为构建产物勿读改删） | 根 `agent-core-architecture-context.md` 描述的是**外部 CodingAgent 仓**，勿当本仓事实 |

## 常用命令（可复制执行）

| 场景 | 命令 |
|---|---|
| 静态契约门禁（Check 1–11） | `cd /data/project/Web && node script/verify-parity-contracts.mjs` |
| 后端构建指定进程 | `cd /data/project/Web/backend && ./control.sh build chathost`（无参编译全部 11 目标） |
| 后端数据库迁移 | `cd /data/project/Web/backend && ./control.sh migrate`（支持 `-only <白名单表>`） |
| 后端启停 / 状态 / 日志 | `./control.sh start \| stop \| restart \| status \| logs <proc>`（无参 `start` 含 8 常驻且 `gateway` 最后，不含 `ingame`） |
| 后端单测（全量 / 单包） | `cd /data/project/Web/backend && go test ./biz/service/...`（全量 `./...`，`go-sqlite3` 需 `gcc`） |
| 后端 DB 集成用例 | `TEST_MYSQL_DSN=... go test -tags integration ./biz/repository/...` |
| 前端开发 / 类型检查 / 单测 | `cd /data/project/Web/frontend && pnpm dev \| pnpm run typecheck \| pnpm test` |
| 前端单文件测试 | `cd /data/project/Web/frontend && pnpm test -- src/stores/__tests__/chatStore.test.ts` |
| 前端构建（dev/pre/prod） | `cd /data/project/Web/frontend && pnpm build:dev \| pnpm build:pre \| pnpm build:prod` |
| JS DS 壳测试 | `cd /data/project/Web/backend/game/js-ds-shell && npm test` |

## 硬红线（Hard Guardrails）

1. **跨仓两段式兼容**：与 CodingAgent 联调/独立发布时，任一侧 N 版必须兼容对侧 N-1 版；删接口/改路由/删改字段或错误码一律两段式（先兼容保留再下线）。
2. **无状态与无 CFS**：工作区/快照全走 COS V2 CAS（`v2_cas`）+ Redis Streams；禁引进程态会话粘滞、CFS 挂载、`agent-cli` 子进程。
3. **单副本禁忌**：`app/aigc`（进程内模型池/限流锁）与 `app/gamestate`（纯内存 64 分片会话表）**必须单副本部署**。
4. **积分与建表唯一入口**：禁止直写 `point_*` 表，一律经 `PointService`；AutoMigrate 只放 `app/migrate`，业务进程禁跑迁移。
5. **网关 fail-closed**：`routes`/`access_rules` 为空拒启动，`PolicyUnset` 拒全量，未命中规则仅允许 `creator`；8003 内部免凭据昵称登录严禁暴露公网。
6. **错误码与监控**：透传业务码用 `*errcode.Error` 整颗上抛（禁 `fmt.Errorf("%s: %w", errcode.X.Message, err)`）；新增错误码须登记 `biz/errcode/metric.go`（且先查重防撞码！见 `hotspots-and-risks.md`）。
7. **禁信仓内过期文档**：已发现 `chathost/AGENTS.md`、`api/AGENTS.md`、`ops/AGENTS.md`、`control.sh` 注释、`agent-core-architecture-context.md` 与代码不符，详见 `hotspots-and-risks.md`。

## 2. 按任务路由（渐进式披露）

> 来源标记：`[Script]` 脚本确定性抽取 · `[Exec]` 实测命令验证 · `[Read]` 源码直读 · `[Infer]` 静态推断（未构造运行复现）。

| 想做什么 / 回答什么问题 | 只读这份文件 |
|---|---|
| 全局拓扑、11 进程职责、223 包影响半径、端口/Filter 与跨仓边界 | [architecture.md](architecture.md) · [generated/dep-graph.json](generated/dep-graph.json) |
| MySQL 归属（172+27+1 表）、唯一键、`migrate` 顺序、Redis/COS 前缀 | [data-model.md](data-model.md) |
| chathost/gateway/V2 CAS/积分/AIGC/防沉迷/前端主链路锚点 | [core-flows.md](core-flows.md) |
| 系统不变量、并发锁序、状态机与切斯特顿栅栏 | [invariants.md](invariants.md) |
| 常见改动配方（改什么 → 动哪几个文件 + 黄金样板 + 门禁） | [change-recipes.md](change-recipes.md) |
| 构建/单测矩阵/增量 CI/静态门禁 Check 1–11/联调排错 | [testing-and-debug.md](testing-and-debug.md) · [generated/test-map.json](generated/test-map.json) |
| Git 热点榜、Revert 历史、**已证实 Bug/风险、自失效指纹与文档漂移清单** | [hotspots-and-risks.md](hotspots-and-risks.md) · [generated/findings.json](generated/findings.json) |
| 关键架构决策（ADR 浓缩）与废案约束 | [decisions-index.md](decisions-index.md) |
| **无损细节附录**（次要进程 cron/worker/连接池/ACE 缓存/删表 · 网关/BFF 精确契约 · 前端 `mustSettle`/队列/SSE/WS/Ops 导航/CDN 版本） | [details/backend-services.md](details/backend-services.md) · [details/gateway-chathost-contracts.md](details/gateway-chathost-contracts.md) · [details/frontend-ops-runtime.md](details/frontend-ops-runtime.md) |
| 显性规范（`.cursor/rules`）、服务 YAML 端口/超时/Filter/Profile、`config/*.go`、守卫单测与 CI 差异（单读摘要） | [details/auto-explicit-truths.md](details/auto-explicit-truths.md) · [generated/explicit-truths.json](generated/explicit-truths.json) |
| 跨仓联合契约与机器可读 JSON 账本 | [../cross-repo-contracts.md](../cross-repo-contracts.md) · [generated/index.json](generated/index.json) · [generated/repo-map.json](generated/repo-map.json) · [generated/hotspots.json](generated/hotspots.json) · [generated/backend-inventory.json](generated/backend-inventory.json) · [generated/schema-inventory.json](generated/schema-inventory.json) · [generated/frontend-inventory.json](generated/frontend-inventory.json) · [generated/chathost-gateway-constants.json](generated/chathost-gateway-constants.json) |
