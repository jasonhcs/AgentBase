# 存量仓库运行时上下文（Context）

> 维护者：`02 需求与方案 Bot`（只读探测生成，落盘于交付树之外的共享 `<artifact_dir>`，后续按需增量更新）
> 原则：仅记录从目标仓库真实读取与实测确认的事实，禁止猜测未核实的路径或命令。
> 正文软预算建议 ≤ 15 KB。只列任务触达的拓扑、命令、基线与两级调用链，禁止粘贴全仓目录树。原始探针日志置于 `<artifact_dir>/logs/`，正文以相对路径 + 命令 + 退出码索引。

## 1. 仓库与分支基线（兼容单仓与多仓）

| 任务级字段 | 值 |
| --- | --- |
| 任务标识（`task_id`） | `<task-slug>` |
| 共享工件目录（绝对路径，交付树外） | `<artifact_dir_abs>` |
| 探测时间 | `<YYYY-MM-DD HH:MM>` |
| 环境档案（`env_profile`） | `<按 repo_id 引用派单中的档案或 NONE>` |
| 版本与未改基线探针 | `<逐仓实测版本、基线、证据索引、差异标 ENV_PROFILE_DRIFT>` |

> Env Profile 仅在 `<AGENTBASE_PATH>/.env-profiles/<project-slug>.md` 本机存放，严禁复制到业务仓或提交。仅加速预检，02/04 首次复用分别轻探版本和基线，05 独立实测。漂移随交付上报，收口后由本机维护者更新隐藏档案。

**目标仓库清单**（单仓填 1 行，多仓逐仓列举）：

| 仓库标识（`repo_id`） | 目标仓库路径 | 基准分支 / Commit SHA | 交付分支 / Worktree | 角色定位（单仓/上游/下游） |
| --- | --- | --- | --- | --- |
| `<repo_a>` | `<repo_path>` | `<base_branch>` / `<base_commit_sha>` | `<delivery_branch>` / `<worktree_path>` | `<单仓 \| 上游 \| 下游>` |

## 2. 存量前后端 / 跨仓拓扑定位

| 仓库（`repo_id`） | 模块 / 层次 | 相对路径 | 职责与核心入口（`path:line`） | 证据来源 |
| --- | --- | --- | --- | --- |
| `<repo_a>` | 后端服务 / API 层 | `<backend_api_dir>` | `<entry_file:line>` | 实际读取 |
| `<repo_a>` | 后端领域 / 数据层 | `<backend_domain_dir>` | `<model_or_repo_file:line>` | 实际读取 |
| `<repo_a>` | 前端页面 / 路由层 | `<frontend_pages_dir>` | `<route_or_page_file:line>` | 实际读取 |
| `<repo_a>` | 前端状态 / API 客户端 | `<frontend_api_dir>` | `<api_client_file:line>` | 实际读取 |
| `<repo_a>` | 共享类型 / 接口定义 | `<shared_schema_dir>` | `<schema_file:line>` | 实际读取 |

## 3. 运行时探测的校验命令（按实际配置文件提取）

> 标明仓库构建配置、任务脚本、CI 配置等真实来源。若仅在档案发现外置冒烟命令，先核实入口、基线与隔离条件，单列探针依据，禁止把档案描述当成仓内配置。缺失填 `NONE`。
> 可用性口径：`STATIC_ONLY`（仅从配置文件静态读取，尚未在当前运行时实跑验证，严禁误标为已验证可用）｜`BASELINE_VERIFIED`（已在当前基线实跑核实）｜`NOT_CONFIGURED`（仓库未配置）｜`UNAVAILABLE`（已核实环境不可用）。

| 仓库（`repo_id`） | 校验项 | 执行目录 | 真实命令 | 发现依据（`path:line`） | 环境可用性 |
| --- | --- | --- | --- | --- | --- |
| `<repo_a>` | 后端单元测试 | `<dir>` | `<backend_unit_test_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| `<repo_a>` | 后端集成 / 接口测试 | `<dir>` | `<backend_integration_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| `<repo_a>` | 后端静态检查 / Lint | `<dir>` | `<backend_lint_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| `<repo_a>` | 前端类型检查 | `<dir>` | `<frontend_typecheck_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| `<repo_a>` | 前端构建 | `<dir>` | `<frontend_build_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| `<repo_a>` | 前端单元测试 | `<dir>` | `<frontend_unit_test_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| `<repo_a>` | L2 真实字节串联与 N/N-1 回放 | `<dir>` | `<compat_replay_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| `<repo_a>` | L3 真实进程与无头浏览器/隔离存储 | `<dir>` | `<启动、最小 E2E、清理命令>` | `<配置或经核实的探针依据>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |

## 4. 工具链依赖、存量约束与高风险敏感区

- **子模块 / 静态资产就绪状态**：`<NONE 或逐仓列出基线锁定子模块路径、锁定提交及隔离工作区初始化状态；若隔离工作区未初始化导致基线测试失败，04 开工前须先报 01 确认检出锁定版本或签发 waiver_ref，严禁擅改 gitlink>`
- **鉴权 / 权限入口**：`<repo_id:auth_path:line>` — `<当前校验方式简述>`
- **持久化 / 迁移规范**：`<repo_id:migration_path>` — `<存量表结构或迁移约定>`
- **共享契约与上下游消费方**：`<repo_id:consumer_path:line>` — `<依赖本接口/字段的存量调用方>`
- **已知环境限制**：`<如离线环境、无浏览器运行时、需隔离副本承载构建产物等>`

## 5. 既有缺陷调用链实证（以现网缺陷为由立项新增基础设施时必填）

> 若不涉及以「现网存在某缺陷/未初始化/漏洞」为由立项新增基础设施模块，填 `N/A`；否则必须提供精确的两级调用链源码证据，严禁将仅在单测桩中跳过的初始化误判为生产缺陷。

| 缺陷描述 | 精确两级调用链源码证据（`caller -> callee`，含 `repo_id:path:line`） | 排除单测桩假阳性核验 |
| --- | --- | --- |
| `<N/A 或具体现网缺陷>` | `<caller_file:line -> callee_file:line>` | `<确认生产入口路径真实触发，非单测桩跳过>` |

## 6. 交付发布预检（06 Release Pre-check，可选）

> 群主要求合主干、推远端或建 MR/PR 时由 01 在立项或锁稿阶段核实，02 按派单摘录，未核实项列待办。纯本地试跑或调研可填 `release_precheck=N/A`，预检不授予发布权限。

- `release_precheck=<repo_id、核验时间、证据与待办>`
- 变更单与远端钩子　`<提交格式、单号标记、当前单据状态是否允许提交>`
- 分支与 MR/PR　`<主干直推或提单、CLI/Token 认证及 push option 支持、缺通道时提前告知群主网页建单>`，不得绕过鉴权或记录凭据。
- 上线顺序与基线前移　`<多仓先合先发顺序、干净 cherry-pick/rebase、最小复验命令及快照更新>`，冲突立即停报，禁止强推主干。
