# 存量仓库运行时上下文（Context）

> 维护者：`02 需求与方案 Bot`（只读探测生成，落盘于交付树之外的共享 `<artifact_dir>`，后续按需增量更新）
> 原则：仅记录从目标仓库真实读取与实测确认的事实，禁止猜测未核实的路径或命令。

## 1. 仓库与分支基线

| 字段 | 值 |
| --- | --- |
| 任务标识（`task_id`） | `<task-slug>` |
| 共享工件目录（绝对路径，交付树外） | `<artifact_dir_abs>` |
| 目标仓库路径 | `<repo_path>` |
| 基准分支 / Commit SHA | `<base_branch>` / `<base_commit_sha>` |
| 交付分支 / Worktree | `<delivery_branch>` / `<worktree_path>` |
| 探测时间 | `<YYYY-MM-DD HH:MM>` |

## 2. 存量前后端拓扑定位

| 模块 / 层次 | 相对路径 | 职责与核心入口（`path:line`） | 证据来源 |
| --- | --- | --- | --- |
| 后端服务 / API 层 | `<backend_api_dir>` | `<entry_file:line>` | 实际读取 |
| 后端领域 / 数据层 | `<backend_domain_dir>` | `<model_or_repo_file:line>` | 实际读取 |
| 前端页面 / 路由层 | `<frontend_pages_dir>` | `<route_or_page_file:line>` | 实际读取 |
| 前端状态 / API 客户端 | `<frontend_api_dir>` | `<api_client_file:line>` | 实际读取 |
| 共享类型 / 接口定义 | `<shared_schema_dir>` | `<schema_file:line>` | 实际读取 |

## 3. 运行时探测的校验命令（按实际配置文件提取）

> 所有命令须标明在哪个仓库配置文件（如构建配置、任务脚本、CI 配置）中真实发现；不存在则填 `NONE`。
> 可用性口径：`STATIC_ONLY`（仅从配置文件静态读取，尚未在当前运行时实跑验证，严禁误标为已验证可用）｜`BASELINE_VERIFIED`（已在当前基线实跑核实）｜`NOT_CONFIGURED`（仓库未配置）｜`UNAVAILABLE`（已核实环境不可用）。

| 校验项 | 执行目录 | 真实命令 | 发现依据（`path:line`） | 环境可用性 |
| --- | --- | --- | --- | --- |
| 后端单元测试 | `<dir>` | `<backend_unit_test_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| 后端集成 / 接口测试 | `<dir>` | `<backend_integration_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| 后端静态检查 / Lint | `<dir>` | `<backend_lint_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| 前端类型检查 | `<dir>` | `<frontend_typecheck_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| 前端构建 | `<dir>` | `<frontend_build_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| 前端单元测试 | `<dir>` | `<frontend_unit_test_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |
| 浏览器 E2E 验证 | `<dir>` | `<browser_e2e_cmd>` | `<config_file:line>` | `STATIC_ONLY \| BASELINE_VERIFIED \| NOT_CONFIGURED \| UNAVAILABLE` |

## 4. 存量约束与高风险敏感区

- **鉴权 / 权限入口**：`<auth_path:line>` — `<当前校验方式简述>`
- **持久化 / 迁移规范**：`<migration_path>` — `<存量表结构或迁移约定>`
- **共享契约与上下游消费方**：`<consumer_path:line>` — `<依赖本接口/字段的存量调用方>`
- **已知环境限制**：`<如离线环境、无浏览器运行时、需隔离副本承载构建产物等>`
